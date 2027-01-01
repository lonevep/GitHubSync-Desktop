# -*- coding: utf-8 -*-
"""
GitHub Sync - 本地运行的 GitHub 仓库同步工具（零第三方依赖）

功能：
  1. 用 Personal Access Token（或本机 gh 登录）连接 GitHub，令牌用 Windows DPAPI 加密保存在本机
  2. 列出 / 连接自己的仓库，浏览仓库文件树，下载文件或整个文件夹
  3. 新建仓库（公开 / 私有，可选初始化 README）
  4. 把本地文件或整个文件夹上传到仓库任意目录，一次提交完成

与 GitHub 通信仍需要网络；除此之外不依赖任何第三方服务或包。
"""

import base64
import ctypes
import json
import os
import posixpath
import queue
import re
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import webbrowser
from collections import defaultdict
from pathlib import Path

import requests
import tkinter as tk

import ghweb
from tkinter import filedialog, font, messagebox, simpledialog, ttk

APP_NAME = "GitHub Sync"
APP_VERSION = "1.2.0"  # 发布新版本时修改这里；打包后在「设置与关于」页可见
# 更新来源：最新版本号读取自这个仓库的 GitHub Releases（标记为 Latest 的那个，标签形如 v1.2.0）。
# 每个已安装的版本都固定查询这里，所以发布新版本后，旧版本都能看到最新的版本号。
UPDATE_REPO = "lonevep/GitHubSync-Desktop"
API = "https://api.github.com"
MAX_FILE_SIZE = 100 * 1024 * 1024  # GitHub 单文件上限 100 MiB
IGNORED_DIRS = {".git", "__pycache__", ".idea", ".vscode", "node_modules"}
CONFIG_DIR = Path(os.environ.get("APPDATA") or Path.home()) / "GitHubSync"
TOKEN_FILE = CONFIG_DIR / "token.bin"
SETTINGS_FILE = CONFIG_DIR / "settings.json"

try:
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
except OSError:
    pass


def fmt_size(n):
    n = float(n)
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024:
            return "%.0f %s" % (n, unit) if unit == "B" else "%.1f %s" % (n, unit)
        n /= 1024
    return "%.1f TB" % n


class SystemTrustAdapter(requests.adapters.HTTPAdapter):
    """用 Windows 系统证书库验证 HTTPS，与浏览器、gh 的信任范围一致。

    requests 默认只认自带的证书列表；开启 Watt Toolkit（Steam++）之类的 GitHub 加速器后，
    连接由加速器转发并使用它签发的证书，那份列表里没有它，会报 CERTIFICATE_VERIFY_FAILED。
    这里仍然校验证书，只是改为使用系统信任的证书。"""

    def init_poolmanager(self, *args, **kw):
        kw["ssl_context"] = ssl.create_default_context()
        return super().init_poolmanager(*args, **kw)


def new_session():
    session = requests.Session()
    session.mount("https://", SystemTrustAdapter())
    return session


# ----------------------------------------------------------------------------
# 令牌本机加密存储（Windows DPAPI；其他系统退化为明文并提示）
# ----------------------------------------------------------------------------
def _dpapi(data: bytes, protect: bool) -> bytes:
    from ctypes import wintypes

    class BLOB(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    entropy = b"GitHubSync-token-v1"
    buf_in = ctypes.create_string_buffer(data, len(data))
    blob_in = BLOB(len(data), ctypes.cast(buf_in, ctypes.POINTER(ctypes.c_char)))
    buf_ent = ctypes.create_string_buffer(entropy, len(entropy))
    blob_ent = BLOB(len(entropy), ctypes.cast(buf_ent, ctypes.POINTER(ctypes.c_char)))
    blob_out = BLOB()

    fn = ctypes.windll.crypt32.CryptProtectData if protect else ctypes.windll.crypt32.CryptUnprotectData
    fn.argtypes = [ctypes.POINTER(BLOB), ctypes.c_wchar_p, ctypes.POINTER(BLOB),
                   ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(BLOB)]
    fn.restype = wintypes.BOOL
    local_free = ctypes.windll.kernel32.LocalFree
    local_free.argtypes = [ctypes.c_void_p]
    local_free.restype = ctypes.c_void_p

    if not fn(ctypes.byref(blob_in), None, ctypes.byref(blob_ent), None, None, 0, ctypes.byref(blob_out)):
        raise OSError("DPAPI 调用失败，错误码 %d" % ctypes.GetLastError())
    try:
        return ctypes.string_at(blob_out.pbData, blob_out.cbData)
    finally:
        local_free(ctypes.cast(blob_out.pbData, ctypes.c_void_p))


def save_token(token: str) -> str:
    token = token.strip()
    if not token:
        TOKEN_FILE.unlink(missing_ok=True)
        return "已清除本机保存的令牌"
    if sys.platform == "win32":
        TOKEN_FILE.write_bytes(_dpapi(token.encode("utf-8"), True))
        return "令牌已用 Windows DPAPI 加密保存（仅当前 Windows 账户可解密）"
    TOKEN_FILE.write_text(token, encoding="utf-8")
    try:
        os.chmod(TOKEN_FILE, 0o600)
    except OSError:
        pass
    return "警告：当前系统不支持 DPAPI，令牌以明文保存于 " + str(TOKEN_FILE)


def load_token() -> str:
    if not TOKEN_FILE.exists():
        return ""
    raw = TOKEN_FILE.read_bytes()
    if sys.platform == "win32":
        try:
            return _dpapi(raw, False).decode("utf-8")
        except Exception:
            return ""
    return raw.decode("utf-8", errors="replace").strip()


def token_from_gh() -> str:
    """复用本机已登录的 GitHub CLI 令牌。"""
    try:
        out = subprocess.run(["gh", "auth", "token"], capture_output=True, text=True, timeout=15)
    except (OSError, subprocess.SubprocessError):
        return ""
    return out.stdout.strip() if out.returncode == 0 else ""


# ----------------------------------------------------------------------------
# ----------------------------------------------------------------------------
# 版本与更新检查
# ----------------------------------------------------------------------------
def parse_version(text):
    """把 "v1.2.3" / "1.2" 解析成可比较的数字元组；无法识别时返回 None。"""
    m = re.search(r"(\d+)\.(\d+)(?:\.(\d+))?", str(text or ""))
    return tuple(int(x or 0) for x in m.groups()) if m else None


def compare_versions(latest, current=APP_VERSION):
    """返回 update（有新版本）/ latest（已是最新）/ ahead（当前版本比已发布的新）/ unknown。"""
    a, b = parse_version(latest), parse_version(current)
    if not a or not b:
        return "unknown"
    return "update" if a > b else "ahead" if a < b else "latest"


def load_settings():
    try:
        data = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_settings(data):
    try:
        SETTINGS_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        return True
    except OSError:
        return False


def update_repo_name():
    """当前生效的更新来源（owner/repo）：在设置里改过就用改过的，否则用默认值。"""
    custom = str(load_settings().get("update_repo") or "").strip()
    return custom if re.fullmatch(r"[\w.-]+/[\w.-]+", custom) else UPDATE_REPO


def fetch_latest_version(repo=None, token=""):
    """查询仓库在 GitHub Releases 中标记为 Latest 的版本。

    成功时返回 {"version": "1.2.0" 或 None, "tag": ..., "url": 发布页, "published": 日期, "name": 标题}；
    version 为 None 表示该仓库还没有发布过 Release。断网、被限流等情况抛出 GitHubError。
    """
    repo = repo or update_repo_name()
    headers = {"Accept": "application/vnd.github+json", "User-Agent": APP_NAME + "/" + APP_VERSION}
    if token:
        headers["Authorization"] = "Bearer " + token
    releases_url = "https://github.com/%s/releases" % repo
    try:
        resp = new_session().get(API + "/repos/%s/releases/latest" % repo, headers=headers, timeout=15)
    except requests.RequestException:
        raise GitHubError("无法连接更新服务器，请检查网络后重试")
    if resp.status_code == 404:  # 仓库不存在，或仓库还没有发布过 Release
        return {"version": None, "tag": "", "url": releases_url, "published": "", "name": ""}
    if resp.status_code in (403, 429):
        raise GitHubError("查询过于频繁，已被 GitHub 暂时限制，请稍后再试")
    if resp.status_code >= 400:
        raise GitHubError("更新服务器返回错误（HTTP %d）" % resp.status_code)
    try:
        data = resp.json() or {}
    except ValueError:
        raise GitHubError("更新服务器返回了无法识别的内容")
    tag = str(data.get("tag_name") or "").strip()
    return {"version": (tag[1:] if tag[:1] in "vV" else tag) or None, "tag": tag,
            "url": data.get("html_url") or releases_url,
            "published": str(data.get("published_at") or "")[:10], "name": data.get("name") or ""}


def describe_update(info):
    """把查询结果整理成界面使用的状态。"""
    if info["version"]:
        state = compare_versions(info["version"])
    else:
        state = "unreleased"
    info.update(state=state)
    return info


# ----------------------------------------------------------------------------
# GitHub REST 客户端
# ----------------------------------------------------------------------------
class GitHubError(Exception):
    pass


class GitHubClient:
    def __init__(self, token: str):
        self.session = new_session()
        self.session.headers.update({
            "Authorization": "Bearer " + token,
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": APP_NAME + "/" + APP_VERSION,
        })

    # -- 基础请求 -----------------------------------------------------------
    def request(self, method: str, path: str, timeout=120, **kw):
        url = path if path.startswith("http") else API + path
        last = None
        for attempt in range(3):
            try:
                resp = self.session.request(method, url, timeout=timeout, **kw)
            except requests.RequestException as exc:
                last = exc
                time.sleep(1.5 * (attempt + 1))
                continue
            if resp.status_code == 403 and resp.headers.get("X-RateLimit-Remaining") == "0":
                reset = int(resp.headers.get("X-RateLimit-Reset", 0))
                raise GitHubError("已触发 GitHub API 频率限制，将在 %s 恢复"
                                  % time.strftime("%H:%M:%S", time.localtime(reset)))
            if resp.status_code >= 400:
                try:
                    msg = resp.json().get("message", resp.text)
                except ValueError:
                    msg = resp.text
                raise GitHubError("GitHub API 返回 %d：%s" % (resp.status_code, msg))
            return resp
        raise GitHubError("网络错误，无法连接 GitHub：%s" % last)

    def get(self, path, **params):
        return self.request("GET", path, params=params).json()

    def get_paged(self, path, **params):
        params.update({"per_page": 100, "page": 1})
        items = []
        while True:
            resp = self.request("GET", path, params=params)
            page = resp.json()
            items.extend(page)
            if not page or 'rel="next"' not in resp.headers.get("Link", ""):
                return items
            params["page"] += 1

    # -- 账号 / 仓库 ---------------------------------------------------------
    def get_user(self):
        return self.get("/user")

    def list_repos(self):
        return self.get_paged("/user/repos", sort="updated", affiliation="owner,collaborator")

    def get_repo(self, owner, repo):
        return self.get("/repos/%s/%s" % (owner, repo))

    def create_repo(self, name, description="", private=True, auto_init=True):
        return self.request("POST", "/user/repos", json={
            "name": name, "description": description,
            "private": private, "auto_init": auto_init,
        }).json()

    def delete_repo(self, owner, repo):
        self.request("DELETE", "/repos/%s/%s" % (owner, repo))

    def list_tree(self, owner, repo, ref):
        """返回文件树条目列表（含目录与文件）；空仓库返回 []。"""
        return self.get("/repos/%s/%s/git/trees/%s" % (owner, repo, ref), recursive="1").get("tree", [])

    # -- 上传：所有文件合并为一次提交 ------------------------------------------
    @staticmethod
    def _ancestors(rdir):
        """目录本身及其全部上级目录；根目录用 '' 表示。"""
        out = [""]
        parts = rdir.split("/") if rdir else []
        for i in range(1, len(parts) + 1):
            out.append("/".join(parts[:i]))
        return out

    def upload(self, owner, repo, branch, items, message, log=print):
        """
        items: [(local_path, remote_posix_path), ...]
        取 HEAD -> 逐文件建 blob -> 自底向上建 tree -> 建 commit -> 更新分支引用
        """
        root_tree, parents, existing = None, [], {}
        try:
            head_sha = self.get("/repos/%s/%s/git/ref/heads/%s" % (owner, repo, branch))["object"]["sha"]
            root_tree = self.get("/repos/%s/%s/git/commits/%s" % (owner, repo, head_sha))["tree"]["sha"]
            parents = [head_sha]
            existing = {e["path"]: e["sha"] for e in self.list_tree(owner, repo, root_tree)}
        except GitHubError as exc:
            if "API 返回 409" not in str(exc):   # 409 = 空仓库，尚无提交
                raise

        # 1. 目录骨架：remote_dir -> [(mode, type, sha, local, name), ...]
        tree_entries = defaultdict(list)
        for local, remote in items:
            remote = remote.strip("/")
            if not remote:
                raise GitHubError("远程路径为空：%s" % local)
            rdir, rname = posixpath.split(remote)
            for anc in self._ancestors(rdir):
                tree_entries.setdefault(anc, [])
            tree_entries[rdir].append(("100644", "blob", None, Path(local), rname))

        # 2. 逐文件创建 blob
        blobs = 0
        for entries in tree_entries.values():
            for idx, (mode, typ, _, local, name) in enumerate(entries):
                if local.stat().st_size > MAX_FILE_SIZE:
                    raise GitHubError("文件超过 100 MiB，无法上传：%s" % local)
                content = base64.b64encode(local.read_bytes()).decode("ascii")
                sha = self.request("POST", "/repos/%s/%s/git/blobs" % (owner, repo), json={
                    "content": content, "encoding": "base64"}).json()["sha"]
                entries[idx] = (mode, typ, sha, None, name)
                blobs += 1
                log("  已上传数据 %d/%d  %s" % (blobs, len(items), name))
        log("  数据上传完成，正在生成目录树…")

        # 3. 自底向上建 tree：子目录先建，再把子树 sha 挂到父目录
        dir_shas = {}
        depth_of = lambda d: 0 if not d else d.count("/") + 1   # 根目录 0，一级目录 1，依此类推
        for depth in sorted({depth_of(d) for d in tree_entries}, reverse=True):
            for rdir in [d for d in tree_entries if depth_of(d) == depth]:
                payload = {"tree": [{"path": name, "mode": mode, "type": typ, "sha": sha}
                                    for mode, typ, sha, _, name in tree_entries[rdir]]}
                base = existing.get(rdir) if rdir else root_tree
                if base:
                    payload["base_tree"] = base
                dir_shas[rdir] = self.request("POST", "/repos/%s/%s/git/trees" % (owner, repo), json=payload).json()["sha"]
                if rdir:
                    tree_entries[posixpath.dirname(rdir)].append(
                        ("040000", "tree", dir_shas[rdir], None, posixpath.basename(rdir)))

        # 4. 提交并更新分支引用
        commit = self.request("POST", "/repos/%s/%s/git/commits" % (owner, repo), json={
            "message": message, "tree": dir_shas[""], "parents": parents}).json()
        if parents:
            self.request("PATCH", "/repos/%s/%s/git/refs/heads/%s" % (owner, repo, branch),
                         json={"sha": commit["sha"]})
        else:
            self.request("POST", "/repos/%s/%s/git/refs" % (owner, repo),
                         json={"ref": "refs/heads/" + branch, "sha": commit["sha"]})
        return commit

    # -- 下载 -----------------------------------------------------------------
    def _write_blob(self, owner, repo, sha, dest: Path, log):
        dest.parent.mkdir(parents=True, exist_ok=True)
        content = base64.b64decode(self.get("/repos/%s/%s/git/blobs/%s" % (owner, repo, sha))["content"])
        dest.write_bytes(content)
        log("  已下载 %s (%s)" % (dest, fmt_size(len(content))))

    def download(self, owner, repo, entry, dest_dir: Path, log=print):
        """entry 为 list_tree 中的条目；目录会递归下载其全部文件。返回文件数。"""
        if entry["type"] == "blob":
            self._write_blob(owner, repo, entry["sha"], dest_dir / entry["path"], log)
            return 1
        count = 0
        for child in self.list_tree(owner, repo, entry["sha"]):
            if child["type"] == "blob":
                count += 1
                self._write_blob(owner, repo, child["sha"], dest_dir / entry["path"] / child["path"], log)
        return count

    # -- 修改仓库：删除 / 重命名移动，合并为一次提交 --------------------------------
    def modify(self, owner, repo, branch, deletes=(), renames=(), message="Update"):
        """
        deletes: [仓库内路径]（文件或文件夹）
        renames: [(原路径, 新路径)]，可用来重命名或移动文件 / 文件夹
        做法：在内存里增删目录条目，自底向上重建受影响的目录树，再提交。
        """
        head = self.get("/repos/%s/%s/git/ref/heads/%s" % (owner, repo, branch))["object"]["sha"]
        root_tree = self.get("/repos/%s/%s/git/commits/%s" % (owner, repo, head))["tree"]["sha"]
        children = defaultdict(dict)  # 目录 -> {名称: (mode, type, sha)}
        for e in self.list_tree(owner, repo, root_tree):
            d, n = posixpath.split(e["path"])
            children[d][n] = (e.get("mode") or ("040000" if e["type"] == "tree" else "100644"), e["type"], e["sha"])
        touched = set()

        def drop(path):
            d, n = posixpath.split(path)
            if n not in children.get(d, {}):
                raise GitHubError("仓库中不存在：%s" % path)
            item = children[d].pop(n)
            touched.add(d)
            return item

        def put(path, item):
            d, n = posixpath.split(path)
            if n in children.setdefault(d, {}):
                raise GitHubError("目标路径已存在：%s" % path)
            children[d][n] = item
            touched.add(d)
            for anc in self._ancestors(d)[1:]:   # 新路径经过的中间目录若不存在，补上占位条目
                parent, nm = posixpath.split(anc)
                if nm not in children.setdefault(parent, {}):
                    children[parent][nm] = ("040000", "tree", None)
                    touched.add(parent)

        for p in deletes:
            drop(p)
        for old, new in renames:
            if new.startswith(old.rstrip("/") + "/"):
                raise GitHubError("不能把 %s 移动到它自身内部" % old)
            put(new, drop(old))
        if not touched:
            raise GitHubError("没有需要修改的内容")
        touched = {anc for d in list(touched) for anc in self._ancestors(d)}  # 上级目录都要重建

        depth = lambda d: 0 if not d else d.count("/") + 1
        new_sha = {}
        for d in sorted(touched, key=depth, reverse=True):
            tree = []
            for name, (mode, typ, sha) in children[d].items():
                sub = new_sha.get(name if not d else d + "/" + name)
                if typ == "tree" and sub:
                    sha = sub
                tree.append({"path": name, "mode": mode, "type": typ, "sha": sha})
            new_sha[d] = self.request("POST", "/repos/%s/%s/git/trees" % (owner, repo),
                                      json={"tree": tree}).json()["sha"]
        commit = self.request("POST", "/repos/%s/%s/git/commits" % (owner, repo), json={
            "message": message, "tree": new_sha[""], "parents": [head]}).json()
        self.request("PATCH", "/repos/%s/%s/git/refs/heads/%s" % (owner, repo, branch), json={"sha": commit["sha"]})
        return commit

    def read_blob(self, owner, repo, sha) -> bytes:
        return base64.b64decode(self.get("/repos/%s/%s/git/blobs/%s" % (owner, repo, sha))["content"])

    # -- 完整自检：新建临时私有仓库 -> 上传 -> 校验 -> 删除 -------------------------
    def selftest(self):
        log = lambda s: print("  " + s)
        user = self.get_user()["login"]
        name = "github-sync-selftest-%d" % int(time.time())
        print("自检账号：%s，临时私有仓库：%s" % (user, name))
        self.create_repo(name, private=True, auto_init=False)
        try:
            base = Path(tempfile.mkdtemp(prefix="ghsync_"))
            (base / "hello.txt").write_text("hello github sync", encoding="utf-8")
            (base / "sub" / "deep").mkdir(parents=True)
            (base / "sub" / "deep" / "data.bin").write_bytes(bytes(range(256)) * 64)
            items = [(str(p), "测试/" + p.relative_to(base).as_posix())
                     for p in sorted(base.rglob("*")) if p.is_file()]
            c1 = self.upload(user, name, "main", items, "selftest upload", log)
            tree = self.list_tree(user, name, "main")
            paths = sorted(e["path"] for e in tree if e["type"] == "blob")
            expect = sorted(r for _, r in items)
            if paths != expect or not c1["sha"]:
                raise GitHubError("空仓库首次上传后文件清单不一致：%s" % paths)

            (base / "hello.txt").write_text("hello again", encoding="utf-8")
            (base / "sub" / "new.txt").write_text("new", encoding="utf-8")
            c2 = self.upload(user, name, "main", [
                (str(base / "hello.txt"), "测试/hello.txt"),
                (str(base / "sub" / "new.txt"), "测试/sub/new.txt")], "selftest update", log)
            if [p["sha"] for p in c2["parents"]] != [c1["sha"]]:
                raise GitHubError("第二次提交的父提交不正确")

            latest = {e["path"]: e for e in self.list_tree(user, name, "main")}
            got = base64.b64decode(self.get("/repos/%s/%s/git/blobs/%s" % (user, name, latest["测试/hello.txt"]["sha"]))["content"])
            if got != b"hello again" or "测试/sub/deep/data.bin" not in latest:
                raise GitHubError("增量更新后内容校验失败")

            dl = base / "_download"
            n = self.download(user, name, latest["测试"], dl, lambda s: None)
            if n != 3 or (dl / "测试" / "sub" / "deep" / "data.bin").read_bytes() != bytes(range(256)) * 64:
                raise GitHubError("文件夹下载校验失败（共 %d 个文件）" % n)
            self.modify(user, name, "main", deletes=["测试/sub/deep/data.bin"],
                        renames=[("测试/hello.txt", "测试/hi.txt")], message="selftest modify")
            left = sorted(e["path"] for e in self.list_tree(user, name, "main") if e["type"] == "blob")
            if left != ["测试/hi.txt", "测试/sub/new.txt"]:
                raise GitHubError("删除 / 重命名后文件清单不正确：%s" % left)
            print("自检通过：新建仓库 / 空仓库首次上传 / 增量更新 / 文件夹下载 / 删除 / 重命名移动 全部正常")
        finally:
            self.delete_repo(user, name)
            print("  已删除临时仓库 %s" % name)


# ----------------------------------------------------------------------------
# 图形界面（侧边栏导航 + 卡片式布局）
# ----------------------------------------------------------------------------
C = {
    "bg": "#F3F4F6", "card": "#FFFFFF", "border": "#E5E7EB", "text": "#111827", "muted": "#6B7280",
    "accent": "#2563EB", "accent_d": "#1D4ED8", "accent_soft": "#DBEAFE",
    "btn": "#FFFFFF", "btn_hover": "#F3F4F6",
    "side": "#0D1117", "side_hover": "#161B22", "side_active": "#21262D", "side_text": "#C9D1D9",
    "ok_bg": "#DCFCE7", "ok_fg": "#166534", "warn_fg": "#B91C1C", "head": "#F9FAFB",
    "new_bg": "#FEF3C7", "new_fg": "#92400E", "err_bg": "#FEE2E2",
}
FONT = ("Microsoft YaHei UI", 9)
FONT_SM = ("Microsoft YaHei UI", 8)
FONT_B = ("Microsoft YaHei UI", 9, "bold")
FONT_TITLE = ("Microsoft YaHei UI", 15, "bold")
FONT_LOGO = ("Microsoft YaHei UI", 12, "bold")
NAV = [("repos", "仓库列表"), ("upload", "上传文件 / 文件夹"), ("browse", "浏览与下载"), ("settings", "设置与关于")]


def resource_path(rel: str) -> str:
    """兼容 PyInstaller 打包：资源在 sys._MEIPASS 下。"""
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, rel)


class App(tk.Tk):
    def __init__(self, token=""):
        super().__init__()
        self.title("%s v%s - GitHub 仓库同步" % (APP_NAME, APP_VERSION))
        self.geometry("1080x720")
        self.minsize(920, 620)
        self.configure(bg=C["bg"])
        try:
            self.iconbitmap(resource_path("assets/icon.ico"))
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("GitHubSync.Desktop.1")
        except Exception:  # noqa: BLE001
            pass
        self.client = None
        self.user = None
        self.repo = None
        self.repos = []
        self.tree_entries = []
        self.busy = False
        self.events = queue.Queue()
        self._nav_items = []
        self._active_page = "repos"
        self.site = ghweb.RepoSite(lambda: (self.client, self.repo))
        self.update_info = None  # 最近一次更新查询的结果；None 表示还没有查询过
        self._checking_update = False
        self.update_events = queue.Queue()
        self._build_style()
        self._build()
        self.after(100, self._poll)
        self.log("欢迎使用 GitHub Sync。点「使用 gh 登录」或粘贴访问令牌后连接。")
        if token:
            self.token_var.set(token)
            self.after(200, self.connect)

    # -- 样式 -------------------------------------------------------------------
    def _build_style(self):
        style = ttk.Style(self)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        style.configure(".", font=FONT, background=C["bg"])
        style.configure("Treeview", background=C["card"], fieldbackground=C["card"], foreground=C["text"],
                        rowheight=30, borderwidth=0, font=FONT)
        style.configure("Treeview.Heading", background=C["head"], foreground=C["muted"], relief="flat",
                        font=FONT_B, padding=(10, 8))
        style.map("Treeview.Heading", background=[("active", C["head"])])
        style.map("Treeview", background=[("selected", C["accent_soft"])], foreground=[("selected", C["text"])])
        style.layout("Treeview", [("Treeview.treearea", {"sticky": "nswe"})])
        style.configure("Vertical.TScrollbar", gripcount=0, background="#D1D5DB", darkcolor=C["card"],
                        lightcolor=C["card"], troughcolor=C["card"], bordercolor=C["card"], arrowcolor=C["card"])
        style.configure("TEntry", fieldbackground="white", bordercolor=C["border"], lightcolor=C["border"],
                        darkcolor=C["border"], padding=6)
        style.map("TEntry", bordercolor=[("focus", C["accent"])], lightcolor=[("focus", C["accent"])],
                  darkcolor=[("focus", C["accent"])])
        style.configure("Card.TCheckbutton", background=C["card"], font=FONT)
        style.map("Card.TCheckbutton", background=[("active", C["card"])])

    # -- 基础构件 -----------------------------------------------------------------
    def card(self, parent, **pack):
        outer = tk.Frame(parent, bg=C["border"], padx=1, pady=1)
        outer.pack(**pack)
        inner = tk.Frame(outer, bg=C["card"])
        inner.pack(fill="both", expand=True)
        return inner

    def button(self, parent, text, command, primary=False, **kw):
        bg = C["accent"] if primary else C["btn"]
        fg = "white" if primary else C["text"]
        opts = dict(text=text, command=command, relief="flat", bd=0, cursor="hand2", bg=bg, fg=fg,
                    activebackground=C["accent_d"] if primary else C["btn_hover"], activeforeground=fg,
                    disabledforeground="#9CA3AF", padx=14, pady=6, font=FONT)
        if not primary:
            opts.update(highlightthickness=1, highlightbackground=C["border"], highlightcolor=C["border"])
        opts.update(kw)
        return tk.Button(parent, **opts)

    def tree(self, parent, columns):
        frame = tk.Frame(parent, bg=C["card"])
        frame.pack(fill="both", expand=True)
        t = ttk.Treeview(frame, columns=[c[0] for c in columns], show="headings", selectmode="browse", height=3)
        for key, label, width, anchor in columns:
            t.heading(key, text=label, anchor=anchor)
            t.column(key, width=width, anchor=anchor, stretch=(key == columns[0][0]))
        vsb = ttk.Scrollbar(frame, orient="vertical", command=t.yview)
        t.configure(yscrollcommand=vsb.set)
        t.pack(side="left", fill="both", expand=True)
        vsb.pack(side="left", fill="y")
        return t

    def page_header(self, page, title, subtitle):
        head = tk.Frame(page, bg=C["bg"])
        head.pack(fill="x", pady=(4, 12))
        tk.Label(head, text=title, bg=C["bg"], fg=C["text"], font=FONT_TITLE).pack(side="left")
        tk.Label(head, text=subtitle, bg=C["bg"], fg=C["muted"], font=FONT).pack(side="left", padx=14, pady=(8, 0))

    # -- 布局 -----------------------------------------------------------------------
    def _build(self):
        side = tk.Frame(self, bg=C["side"], width=208)
        side.pack(side="left", fill="y")
        side.pack_propagate(False)
        content = tk.Frame(self, bg=C["bg"])
        content.pack(side="left", fill="both", expand=True)
        self.content = content

        logo = tk.Canvas(side, bg=C["side"], width=44, height=44, highlightthickness=0)
        logo.pack(anchor="w", padx=20, pady=(22, 4))
        logo.create_oval(2, 2, 42, 42, fill=C["accent"], outline="")
        logo.create_line(13, 27, 22, 18, 31, 27, width=4, fill="white", capstyle="round", joinstyle="round")
        logo.create_line(22, 18, 22, 33, width=4, fill="white", capstyle="round")
        tk.Label(side, text="GitHub Sync", bg=C["side"], fg="white", font=FONT_LOGO).pack(anchor="w", padx=20)
        tk.Label(side, text="仓库同步工具  v" + APP_VERSION, bg=C["side"], fg="#8B949E", font=FONT_SM).pack(anchor="w", padx=20, pady=(0, 22))

        nav = tk.Frame(side, bg=C["side"])
        nav.pack(fill="x")
        for idx, (key, label) in enumerate(NAV):
            row = tk.Frame(nav, bg=C["side"], cursor="hand2")
            row.pack(fill="x")
            bar = tk.Frame(row, bg=C["side"], width=3)
            bar.pack(side="left", fill="y")
            lbl = tk.Label(row, text="    " + label, bg=C["side"], fg=C["side_text"], font=FONT, anchor="w", pady=11)
            lbl.pack(side="left", fill="x", expand=True)
            for w in (row, bar, lbl):
                w.bind("<Button-1>", lambda e, k=key: self.show_page(k))
                w.bind("<Enter>", lambda e, i=idx: self._hover(i, True))
                w.bind("<Leave>", lambda e, i=idx: self._hover(i, False))
            self._nav_items.append((row, bar, lbl))
        tk.Label(side, text="连接账号后即可\n同步你的仓库", bg=C["side"], fg="#8B949E", font=FONT_SM,
                 justify="left", anchor="nw").pack(anchor="w", padx=20, pady=20)
        self.side_user = tk.Label(side, text="", bg=C["side"], fg="white", font=FONT_B, anchor="w")
        self.side_user.pack(side="bottom", anchor="w", padx=20, pady=18, fill="x")

        top = tk.Frame(content, bg=C["bg"])
        top.pack(fill="x", padx=24, pady=(20, 10))
        tk.Label(top, text="访问令牌", bg=C["bg"], fg=C["muted"], font=FONT).pack(side="left")
        self.token_var = tk.StringVar()
        ttk.Entry(top, textvariable=self.token_var, show="*", width=34).pack(side="left", padx=8)
        self.button(top, "保存并连接", self.connect, primary=True).pack(side="left")
        self.button(top, "使用 gh 登录", self.use_gh).pack(side="left", padx=6)
        self.button(top, "清除令牌", self.clear_token).pack(side="left")
        self.status_pill = tk.Label(top, text="未连接", bg=C["border"], fg=C["muted"], font=FONT_B, padx=10, pady=3)
        self.status_pill.pack(side="right")

        logcard = self.card(content, side="bottom", fill="x", padx=24, pady=(10, 18))
        head = tk.Frame(logcard, bg=C["card"])
        head.pack(fill="x", padx=14, pady=(8, 2))
        tk.Label(head, text="运行日志", bg=C["card"], fg=C["muted"], font=FONT_B).pack(side="left")
        self.button(head, "清空", self._clear_log, pady=1, padx=10, font=FONT_SM).pack(side="right")
        self.log_text = tk.Text(logcard, height=6, wrap="word", state="disabled", bd=0, bg=C["card"],
                                fg="#374151", font=("Consolas", 9), padx=14, pady=4)
        self.log_text.pack(fill="x", padx=14, pady=(0, 10))
        holder = tk.Frame(content, bg=C["bg"])
        holder.pack(fill="both", expand=True, padx=24)
        holder.pack_propagate(False)  # 内容区严格按剩余空间分配，避免高 DPI 下子控件溢出
        holder.grid_rowconfigure(0, weight=1)
        holder.grid_columnconfigure(0, weight=1)
        self.pages = {}
        for key, _ in NAV:
            page = tk.Frame(holder, bg=C["bg"])
            page.grid(row=0, column=0, sticky="nsew")
            self.pages[key] = page
        self.build_repos(self.pages["repos"])
        self.build_upload(self.pages["upload"])
        self.build_browse(self.pages["browse"])
        self.build_settings(self.pages["settings"])
        self.show_page("repos")


    def _hover(self, idx, on):
        row, bar, lbl = self._nav_items[idx]
        if NAV[idx][0] == self._active_page:
            return
        bg = C["side_hover"] if on else C["side"]
        row.configure(bg=bg)
        lbl.configure(bg=bg)

    def show_page(self, key):
        self._active_page = key
        self.pages[key].tkraise()
        for idx, (k, _) in enumerate(NAV):
            row, bar, lbl = self._nav_items[idx]
            active = k == key
            bg = C["side_active"] if active else C["side"]
            row.configure(bg=bg)
            lbl.configure(bg=bg, fg="white" if active else C["side_text"])
            bar.configure(bg=C["accent"] if active else C["side"])
        if key == "settings":
            self.after(150, self.check_update)  # 打开设置页时自动查询一次最新版本

    def set_status(self, text=None):
        if self.user:
            self.status_pill.configure(text="已连接  " + self.user["login"], bg=C["ok_bg"], fg=C["ok_fg"])
            self.side_user.configure(text="账号  " + self.user["login"])
        elif text:
            self.status_pill.configure(text=text, bg=C["border"], fg=C["muted"])
        else:
            self.status_pill.configure(text="未连接", bg=C["border"], fg=C["muted"])
            self.side_user.configure(text="")

    # -- 页面：设置与关于 -------------------------------------------------------------
    def build_settings(self, page):
        big = ("Microsoft YaHei UI", 13, "bold")
        self.page_header(page, "设置与关于", "查看当前版本与最新版本，检查更新")

        card = self.card(page, fill="x")
        box = tk.Frame(card, bg=C["card"])
        box.pack(fill="x", padx=18, pady=14)
        head = tk.Frame(box, bg=C["card"])
        head.grid(row=0, column=0, columnspan=3, sticky="ew", pady=(0, 10))
        tk.Label(head, text="版本信息", bg=C["card"], fg=C["text"], font=FONT_B).pack(side="left")
        # 按钮放在标题行右侧，整张卡片在最小窗口（920x620）下也能完整显示
        self.button(head, "检查更新", lambda: self.check_update(force=True), primary=True, pady=4).pack(side="right")
        self.button(head, "打开发布页面", self.open_release_page, pady=4).pack(side="right", padx=8)
        tk.Label(box, text="当前版本", bg=C["card"], fg=C["muted"]).grid(row=1, column=0, sticky="w", pady=3)
        tk.Label(box, text="v" + APP_VERSION, bg=C["card"], fg=C["text"], font=big).grid(row=1, column=1, sticky="w", padx=(24, 0), pady=3)
        tk.Label(box, text="最新版本", bg=C["card"], fg=C["muted"]).grid(row=2, column=0, sticky="w", pady=3)
        self.latest_var = tk.StringVar()
        tk.Label(box, textvariable=self.latest_var, bg=C["card"], fg=C["text"], font=big).grid(row=2, column=1, sticky="w", padx=(24, 0), pady=3)
        self.update_pill = tk.Label(box, font=FONT_B, padx=10, pady=3)
        self.update_pill.grid(row=2, column=2, sticky="w", padx=(16, 0), pady=3)
        self.update_detail = tk.Label(box, bg=C["card"], fg=C["muted"], font=FONT_SM, justify="left", anchor="w")
        self.update_detail.grid(row=3, column=0, columnspan=3, sticky="w", pady=(8, 0))
        box.columnconfigure(2, weight=1)
        self._render_update()

        source = self.card(page, fill="x", pady=(14, 0))
        box = tk.Frame(source, bg=C["card"])
        box.pack(fill="x", padx=18, pady=12)
        tk.Label(box, text="更新来源", bg=C["card"], fg=C["text"], font=FONT_B).grid(row=0, column=0, columnspan=4, sticky="w")
        tk.Label(box, text="发布新版本的仓库", bg=C["card"], fg=C["muted"]).grid(row=1, column=0, sticky="w", pady=(10, 0))
        self.update_repo_var = tk.StringVar(value=update_repo_name())
        ttk.Entry(box, textvariable=self.update_repo_var, width=34).grid(row=1, column=1, sticky="w", padx=(16, 0), pady=(10, 0))
        self.button(box, "保存", self.save_update_repo).grid(row=1, column=2, padx=(8, 0), pady=(10, 0))
        self.button(box, "恢复默认", self.reset_update_repo).grid(row=1, column=3, padx=8, pady=(10, 0))
        note = ("新版本以 Release（标签填 vX.Y.Z）发布到这个仓库后，所有已安装的旧版本在「设置与关于」页都能看到最新的版本号。\n"
                "程序数据保存在 %s，令牌经 Windows 加密。" % CONFIG_DIR)
        tk.Label(box, text=note, bg=C["card"], fg=C["muted"], font=FONT_SM, justify="left", anchor="w").grid(
            row=2, column=0, columnspan=4, sticky="w", pady=(10, 0))
        box.columnconfigure(1, weight=1)

    def _set_update_pill(self, text, bg, fg):
        self.update_pill.configure(text=text, bg=bg, fg=fg)

    def _render_update(self):
        """根据查询进度 / 结果刷新版本信息卡片。"""
        repo = update_repo_name()
        if self._checking_update:
            self.latest_var.set("正在查询…")
            self._set_update_pill("检查中", C["accent_soft"], C["accent_d"])
            self.update_detail.configure(text="正在向 GitHub 查询 %s 的最新发布版本" % repo)
            return
        info = self.update_info
        if info is None:
            self.latest_var.set("尚未查询")
            self._set_update_pill("未检查", C["border"], C["muted"])
            self.update_detail.configure(text="打开本页时会自动查询，也可以点击「检查更新」重新查询。")
            return
        checked = "上次检查：" + info["checked"]
        if info["state"] == "error":
            self.latest_var.set("无法获取")
            self._set_update_pill("查询失败", C["err_bg"], C["warn_fg"])
            self.update_detail.configure(text=info["message"] + "（%s）" % checked)
            return
        ver = info["version"]
        self.latest_var.set("v" + ver if ver else "尚未发布")
        pills = {"update": ("有新版本可用", C["new_bg"], C["new_fg"]),
                 "latest": ("已是最新版本", C["ok_bg"], C["ok_fg"]),
                 "ahead": ("当前版本尚未发布", C["accent_soft"], C["accent_d"]),
                 "unknown": ("无法比较版本号", C["border"], C["muted"]),
                 "unreleased": ("更新来源还没有发布版本", C["border"], C["muted"])}
        self._set_update_pill(*pills[info["state"]])
        detail = ""
        if info["published"]:
            detail = "发布于 " + info["published"]
        if info["state"] == "update":
            detail += "  ·  点击「打开发布页面」下载新版本"
        elif info["state"] in ("ahead", "unreleased"):
            detail += "  ·  更新来源：" + repo
        self.update_detail.configure(text=(detail + "  ·  " if detail else "") + checked)

    def check_update(self, force=False):
        """查询最新版本。同一次运行内查询成功过就沿用结果，force=True 时强制重新查询。"""
        if self._checking_update:
            return
        if not force and self.update_info and self.update_info["state"] != "error":
            self._render_update()
            return
        self._checking_update = True
        self._render_update()
        repo = update_repo_name()
        token = load_token()

        def worker():
            try:
                info = describe_update(fetch_latest_version(repo, token))
            except Exception as exc:  # noqa: BLE001
                info = {"state": "error", "message": str(exc)}
            info["checked"] = time.strftime("%Y-%m-%d %H:%M:%S")
            self.update_events.put(info)

        threading.Thread(target=worker, daemon=True).start()

    def open_release_page(self):
        url = self.update_info.get("url") if self.update_info and self.update_info["state"] != "error" else None
        webbrowser.open(url or "https://github.com/%s/releases" % update_repo_name())

    def _apply_update_repo(self, repo):
        data = load_settings()
        if repo == UPDATE_REPO:
            data.pop("update_repo", None)
        else:
            data["update_repo"] = repo
        if not save_settings(data):
            messagebox.showerror(APP_NAME, "无法写入设置文件：\n%s" % SETTINGS_FILE)
            return False
        self.update_repo_var.set(repo)
        self.update_info = None  # 换了更新来源，重新查询
        self.check_update(force=True)
        self.log("更新来源：" + repo)
        return True

    def save_update_repo(self):
        repo = self.update_repo_var.get().strip()
        if not re.fullmatch(r"[\w.-]+/[\w.-]+", repo):
            messagebox.showwarning(APP_NAME, "请按「用户名/仓库名」的格式填写，例如 %s。" % UPDATE_REPO)
            return
        self._apply_update_repo(repo)

    def reset_update_repo(self):
        self._apply_update_repo(UPDATE_REPO)

    # -- 页面：仓库列表 -------------------------------------------------------------
    def build_repos(self, page):
        self.page_header(page, "仓库列表", "选择一个仓库进行同步，或新建仓库")
        card = self.card(page, fill="both", expand=True)
        bar = tk.Frame(card, bg=C["card"])
        bar.pack(fill="x", padx=14, pady=12)
        self.button(bar, "刷新列表", self.load_repos, primary=True).pack(side="left")
        tk.Label(bar, text="  筛选", bg=C["card"], fg=C["muted"]).pack(side="left")
        self.repo_filter = tk.StringVar()
        self.repo_filter.trace_add("write", lambda *_: self._render_repos())
        ttk.Entry(bar, textvariable=self.repo_filter, width=20).pack(side="left", padx=6)
        self.button(bar, "连接选中仓库", self.select_repo).pack(side="right", padx=(6, 0))
        self.button(bar, "README 编辑器", lambda: self.open_site("/edit/README.md"), primary=True).pack(side="right")
        self.button(bar, "模拟 GitHub 网页", lambda: self.open_site("/")).pack(side="right", padx=6)
        self.button(bar, "个人主页", lambda: self.open_site("/profile")).pack(side="right")
        self.repo_tree = self.tree(card, [("name", "名称", 300, "w"), ("vis", "可见性", 90, "w"),
                                          ("branch", "默认分支", 120, "w"), ("updated", "最近推送", 120, "w")])
        self.repo_tree.bind("<Double-1>", lambda e: self.select_repo())

        box = self.card(page, fill="x", pady=(14, 0))
        form = tk.Frame(box, bg=C["card"])
        form.pack(fill="x", padx=14, pady=12)
        self.new_name, self.new_desc = tk.StringVar(), tk.StringVar()
        self.new_private, self.new_init = tk.BooleanVar(value=True), tk.BooleanVar(value=True)
        tk.Label(form, text="新建仓库", bg=C["card"], fg=C["text"], font=FONT_B).grid(row=0, column=0, columnspan=4, sticky="w", pady=(0, 6))
        tk.Label(form, text="仓库名", bg=C["card"], fg=C["muted"]).grid(row=1, column=0, sticky="w", pady=4)
        ttk.Entry(form, textvariable=self.new_name, width=24).grid(row=1, column=1, sticky="w", padx=6)
        tk.Label(form, text="描述", bg=C["card"], fg=C["muted"]).grid(row=1, column=2, sticky="w", padx=(14, 0))
        ttk.Entry(form, textvariable=self.new_desc, width=32).grid(row=1, column=3, sticky="w", padx=6)
        ttk.Checkbutton(form, text="私有仓库", variable=self.new_private, style="Card.TCheckbutton").grid(row=2, column=0, sticky="w", pady=(8, 0))
        ttk.Checkbutton(form, text="初始化 README", variable=self.new_init, style="Card.TCheckbutton").grid(row=2, column=1, sticky="w", padx=6, pady=(8, 0))
        tk.Label(form, text="令牌需要 repo 权限；创建后双击即可连接", bg=C["card"], fg=C["muted"],
                 font=FONT_SM).grid(row=2, column=2, sticky="w", padx=(14, 0), pady=(8, 0))
        self.button(form, "创建仓库", self.create_repo).grid(row=2, column=3, sticky="e", padx=6, pady=(8, 0))
        form.columnconfigure(1, weight=1)
        form.columnconfigure(3, weight=1)

    # -- 页面：上传 -------------------------------------------------------------------
    def build_upload(self, page):
        self.page_header(page, "上传文件 / 文件夹", "所有文件合并为一次提交，同名文件覆盖，其他文件不变")
        target = self.card(page, fill="x")
        row = tk.Frame(target, bg=C["card"])
        row.pack(fill="x", padx=14, pady=10)
        self.target_var = tk.StringVar(value="尚未选择仓库，请先在「仓库列表」中连接。")
        tk.Label(row, text="目标仓库", bg=C["card"], fg=C["muted"]).pack(side="left")
        tk.Label(row, textvariable=self.target_var, bg=C["card"], fg=C["accent"], font=FONT_B).pack(side="left", padx=10)
        self.button(row, "去选择仓库", lambda: self.show_page("repos")).pack(side="right")

        bar = tk.Frame(page, bg=C["bg"])
        bar.pack(fill="x", pady=(12, 8))
        self.button(bar, "添加文件", self.add_files, primary=True).pack(side="left")
        self.button(bar, "添加文件夹", self.add_folder).pack(side="left", padx=6)
        self.button(bar, "移除选中", self.remove_items).pack(side="left")
        self.button(bar, "清空列表", lambda: self._clear_tree(self.up_tree)).pack(side="left", padx=6)
        self.up_count = tk.StringVar(value="待上传 0 个文件")
        tk.Label(bar, textvariable=self.up_count, bg=C["bg"], fg=C["muted"]).pack(side="right")
        self.up_tree = self.tree(page, [("local", "本地路径", 480, "w"), ("remote", "仓库内路径", 360, "w"),
                                        ("size", "大小", 90, "e")])
        self.up_tree.tag_configure("over", foreground=C["warn_fg"])
        self.up_tree.bind("<Double-1>", lambda e: self.edit_remote())

        form = self.card(page, fill="x", pady=(10, 0))
        grid = tk.Frame(form, bg=C["card"])
        grid.pack(fill="x", padx=14, pady=12)
        self.remote_dir, self.commit_msg = tk.StringVar(), tk.StringVar()
        tk.Label(grid, text="上传到目录", bg=C["card"], fg=C["muted"]).grid(row=0, column=0, sticky="w")
        ttk.Entry(grid, textvariable=self.remote_dir, width=20).grid(row=0, column=1, sticky="w", padx=6)
        tk.Label(grid, text="留空 = 仓库根目录；双击列表项可单独修改", bg=C["card"], fg=C["muted"],
                 font=FONT_SM).grid(row=0, column=2, sticky="w", padx=10)
        tk.Label(grid, text="提交信息", bg=C["card"], fg=C["muted"]).grid(row=0, column=3, sticky="e", padx=(20, 0))
        ttk.Entry(grid, textvariable=self.commit_msg, width=26).grid(row=0, column=4, sticky="w", padx=6)
        self.button(grid, "开始上传", self.upload, primary=True, padx=22).grid(row=0, column=5, sticky="e", padx=(10, 0))
        grid.columnconfigure(2, weight=1)

    # -- 页面：浏览 / 下载 --------------------------------------------------------------
    def build_browse(self, page):
        self.page_header(page, "浏览与下载", "查看仓库文件树，下载、编辑、重命名或删除文件")
        card = self.card(page, fill="both", expand=True)
        bar = tk.Frame(card, bg=C["card"])
        bar.pack(fill="x", padx=14, pady=12)
        self.button(bar, "刷新文件树", self.load_tree, primary=True).pack(side="left")
        self.button(bar, "下载选中（文件或整个文件夹）", self.download).pack(side="left", padx=6)
        self.button(bar, "编辑文件", self.edit_selected).pack(side="left", padx=(14, 6))
        self.button(bar, "重命名 / 移动", self.rename_selected).pack(side="left", padx=6)
        self.button(bar, "删除选中", self.delete_selected).pack(side="left", padx=6)
        self.button(bar, "在模拟网页中打开", lambda: self.open_site("/")).pack(side="right")
        self.browse_repo_var = tk.StringVar(value="尚未连接仓库")
        tk.Label(bar, textvariable=self.browse_repo_var, bg=C["card"], fg=C["muted"]).pack(side="right")
        self.br_tree = self.tree(card, [("path", "路径", 620, "w"), ("type", "类型", 80, "w"), ("size", "大小", 100, "e")])

    # -- 通用 ----------------------------------------------------------------------------
    def log(self, msg):
        self.log_text.configure(state="normal")
        self.log_text.insert("end", time.strftime("[%H:%M:%S] ") + str(msg) + "\n")
        self.log_text.see("end")
        self.log_text.configure(state="disabled")

    def _clear_log(self):
        self.log_text.configure(state="normal")
        self.log_text.delete("1.0", "end")
        self.log_text.configure(state="disabled")

    @staticmethod
    def _clear_tree(tree):
        for i in tree.get_children():
            tree.delete(i)

    def _need_client(self):
        if not self.client:
            messagebox.showwarning(APP_NAME, "请先连接 GitHub（填写令牌后点击「保存并连接」）。")
        return bool(self.client)

    def _need_repo(self):
        if not self.repo:
            messagebox.showwarning(APP_NAME, "请先在「仓库列表」中选择并连接一个仓库。")
        return bool(self.repo)

    def _run(self, fn, label, on_done=None):
        if self.busy:
            messagebox.showinfo(APP_NAME, "上一个任务还在执行，请稍候。")
            return
        self.busy = True
        self.status_pill.configure(text=label + "…", bg=C["accent_soft"], fg=C["accent_d"])
        self.config(cursor="watch")

        def worker():
            try:
                result = ("ok", fn())
            except Exception as exc:  # noqa: BLE001
                result = ("err", exc)
            self.events.put((result, on_done, label))

        threading.Thread(target=worker, daemon=True).start()

    def _poll(self):
        try:
            while True:
                (status, payload), on_done, label = self.events.get_nowait()
                if status == "log":
                    self.log(payload)
                    continue
                self.busy = False
                self.config(cursor="")
                self.set_status()
                if status == "ok":
                    self.log(label + "：完成")
                    if on_done:
                        on_done(payload)
                else:
                    self.log(label + "：失败 - " + str(payload))
                    messagebox.showerror(APP_NAME, label + "失败：\n" + str(payload))
        except queue.Empty:
            pass
        try:
            while True:  # 更新查询的结果从后台线程送回界面
                info = self.update_events.get_nowait()
                self._checking_update = False
                self.update_info = info
                self._render_update()
                if info["state"] == "update":
                    self.log("发现新版本 v%s（当前 v%s），可到「设置与关于」页查看。" % (info["version"], APP_VERSION))
                elif info["state"] == "error":
                    self.log("检查更新失败：" + info["message"])
        except queue.Empty:
            pass
        self.after(100, self._poll)

    def log_thread(self, msg):
        self.events.put((("log", msg), None, ""))

    # -- 连接 ------------------------------------------------------------------------------
    def connect(self):
        token = self.token_var.get().strip()
        if not token:
            messagebox.showwarning(APP_NAME, "请输入访问令牌。")
            return
        self.log(save_token(token))
        self.client = GitHubClient(token)

        def done(user):
            self.user = user
            self.log("当前账号：%s" % user["login"])
            self.load_repos()
        self._run(lambda: self.client.get_user(), "连接 GitHub", done)

    def use_gh(self):
        token = token_from_gh()
        if not token:
            messagebox.showwarning(APP_NAME, "未找到 gh 登录信息。可先在终端执行 gh auth login，或直接填写令牌。")
            return
        self.token_var.set(token)
        self.connect()

    def clear_token(self):
        self.token_var.set("")
        self.client = self.user = None
        self.repos, self.repo, self.tree_entries = [], None, []
        self.target_var.set("尚未选择仓库，请先在「仓库列表」中连接。")
        self.browse_repo_var.set("尚未连接仓库")
        self._render_repos()
        self._clear_tree(self.br_tree)
        self.set_status()
        self.log(save_token(""))

    # -- 仓库列表 ------------------------------------------------------------------------------
    def load_repos(self):
        if self._need_client():
            self._run(self.client.list_repos, "获取仓库列表", self._set_repos)

    def _set_repos(self, repos):
        self.repos = repos
        self._render_repos()
        self.log("共 %d 个仓库" % len(repos))

    def _render_repos(self, *_):
        self._clear_tree(self.repo_tree)
        kw = self.repo_filter.get().strip().lower()
        for r in self.repos:
            if kw and kw not in r["full_name"].lower() and kw not in (r.get("description") or "").lower():
                continue
            self.repo_tree.insert("", "end", iid=r["full_name"], values=(
                r["full_name"], "私有" if r["private"] else "公开", r["default_branch"],
                (r.get("pushed_at") or "")[:10].replace("-", "/")))

    def select_repo(self):
        sel = self.repo_tree.selection()
        if not sel:
            messagebox.showwarning(APP_NAME, "请先在列表中选择一个仓库。")
            return
        self.repo = next((r for r in self.repos if r["full_name"] == sel[0]), None)
        if not self.repo:
            return
        r = self.repo
        self.target_var.set("%s   （%s，分支 %s）" % (r["full_name"], "私有" if r["private"] else "公开", r["default_branch"]))
        self.browse_repo_var.set("当前仓库：" + r["full_name"])
        self.log("已连接仓库 %s" % r["full_name"])
        self.site.cache.clear()
        self.load_tree()

    def open_site(self, path="/"):
        """在本机浏览器中打开模拟 GitHub 页面。"""
        if not self._need_repo():
            return
        url = self.site.start() + path
        self.log("已打开模拟网页：" + url)
        webbrowser.open(url)

    def create_repo(self):
        name = self.new_name.get().strip()
        if not name:
            messagebox.showwarning(APP_NAME, "请填写仓库名。")
            return
        if not self._need_client():
            return
        desc, private, init = self.new_desc.get().strip(), self.new_private.get(), self.new_init.get()
        self._run(lambda: self.client.create_repo(name, desc, private, init), "创建仓库 " + name,
                  lambda r: (self.log("仓库已创建：" + r["html_url"]),
                             self.new_name.set(""), self.new_desc.set(""), self.load_repos()))

    # -- 上传 -------------------------------------------------------------------------------------
    def add_files(self):
        self._add_paths(filedialog.askopenfilenames(parent=self, title="选择要上传的文件"))

    def add_folder(self):
        path = filedialog.askdirectory(parent=self, title="选择要上传的文件夹")
        if path:
            self._add_paths([path], is_dir=True)

    def _add_paths(self, paths, is_dir=False):
        base = self.remote_dir.get().strip().strip("/")
        count = 0
        for p in paths:
            root = Path(p)
            files = [root] if root.is_file() else sorted(x for x in root.rglob("*") if x.is_file())
            for f in files:
                if any(part in IGNORED_DIRS for part in f.parts):
                    continue
                rel = f.relative_to(root).as_posix() if is_dir else f.name
                size = f.stat().st_size
                self.up_tree.insert("", "end", values=(str(f), posixpath.join(base, rel) if base else rel, fmt_size(size)),
                                    tags=("over",) if size > MAX_FILE_SIZE else ())
                count += 1
        self.up_count.set("待上传 %d 个文件" % len(self.up_tree.get_children()))
        self.log("已添加 %d 个文件，上传到「%s」" % (count, "/" + base if base else "仓库根目录"))

    def remove_items(self):
        for i in self.up_tree.selection():
            self.up_tree.delete(i)
        self.up_count.set("待上传 %d 个文件" % len(self.up_tree.get_children()))

    def edit_remote(self):
        sel = self.up_tree.selection()
        if not sel:
            return
        local, remote, _ = self.up_tree.item(sel[0], "values")
        new = simpledialog.askstring("修改仓库内路径", "本地文件：\n%s\n\n上传到仓库内的路径（用 / 分隔）：" % local,
                                     parent=self, initialvalue=remote)
        if new is not None and new.strip("/"):
            self.up_tree.set(sel[0], "remote", new.strip("/"))

    def upload(self):
        if not self._need_repo():
            return
        items = [(self.up_tree.set(i, "local"), self.up_tree.set(i, "remote")) for i in self.up_tree.get_children()]
        if not items:
            messagebox.showwarning(APP_NAME, "请先添加要上传的文件或文件夹。")
            return
        missing = [l for l, _ in items if not Path(l).is_file()]
        if missing:
            messagebox.showwarning(APP_NAME, "以下本地文件已不存在，请移除后重试：\n" + "\n".join(missing[:5]))
            return
        msg = self.commit_msg.get().strip() or "Update from %s" % APP_NAME
        owner, name = self.repo["full_name"].split("/", 1)
        self._run(lambda: self.client.upload(owner, name, self.repo["default_branch"], items, msg, self.log_thread),
                  "上传 %d 个文件到 %s" % (len(items), self.repo["full_name"]),
                  lambda c: (self.log("提交 %s 已推送到分支 %s：%s" % (c["sha"][:10], self.repo["default_branch"],
                                                                   self.repo["html_url"] + "/commit/" + c["sha"])),
                             self.load_tree()))

    # -- 浏览 / 下载 ---------------------------------------------------------------------------------
    def load_tree(self):
        if not self._need_repo():
            return
        owner, name = self.repo["full_name"].split("/", 1)
        self._run(lambda: self.client.list_tree(owner, name, self.repo["default_branch"]), "读取文件树",
                  self._render_tree)

    def _render_tree(self, entries):
        self.tree_entries = entries
        self._clear_tree(self.br_tree)
        if not entries:
            self.log("该仓库还没有任何文件，可以在「上传」页上传。")
        for idx, e in enumerate(entries):
            self.br_tree.insert("", "end", iid=str(idx), values=(
                e["path"], "目录" if e["type"] == "tree" else "文件",
                fmt_size(e.get("size", 0)) if e["type"] == "blob" else ""))
        self.log("文件树共 %d 个条目" % len(entries))

    def download(self):
        if not self._need_repo() or not (entry := self._selected_entry()):
            return
        dest = filedialog.askdirectory(parent=self, title="选择保存位置")
        if not dest:
            return
        owner, name = self.repo["full_name"].split("/", 1)
        self._run(lambda: self.client.download(owner, name, entry, Path(dest), self.log_thread),
                  "下载 " + entry["path"], lambda n: self.log("「%s」下载完成，共 %d 个文件" % (entry["path"], n)))

    # -- 修改仓库：删除 / 重命名移动 / 编辑 -------------------------------------------
    def _selected_entry(self):
        sel = self.br_tree.selection()
        if not sel:
            messagebox.showwarning(APP_NAME, "请先在文件树中选择一个条目。")
            return None
        return self.tree_entries[int(sel[0])]

    def _modify(self, label, **ops):
        owner, name = self.repo["full_name"].split("/", 1)
        msg = simpledialog.askstring("提交信息", "这次修改的提交信息：", parent=self,
                                     initialvalue=label) or ""
        self._run(lambda: self.client.modify(owner, name, self.repo["default_branch"], message=msg, **ops),
                  label, lambda c: (self.log("提交 %s：%s" % (c["sha"][:10], msg)), self.load_tree()))

    def delete_selected(self):
        if not self._need_repo() or not (e := self._selected_entry()):
            return
        what = "文件夹「%s」及其中的全部内容" % e["path"] if e["type"] == "tree" else "文件「%s」" % e["path"]
        if messagebox.askyesno("确认删除", "确定要从仓库 %s 删除%s吗？\n\n删除会作为一次提交记录，可以在 GitHub 上恢复。"
                               % (self.repo["full_name"], what), default="no", parent=self):
            self._modify("删除 " + e["path"], deletes=[e["path"]])

    def rename_selected(self):
        if not self._need_repo() or not (e := self._selected_entry()):
            return
        new = simpledialog.askstring("重命名 / 移动", "原路径：%s\n\n输入新的仓库内路径（用 / 分隔，可放到其他目录）："
                                  % e["path"], parent=self, initialvalue=e["path"])
        if not new or new.strip("/") == e["path"]:
            return
        self._modify("移动 %s -> %s" % (e["path"], new), renames=[(e["path"], new.strip("/"))])

    def edit_selected(self):
        if not self._need_repo() or not (e := self._selected_entry()):
            return
        if e["type"] != "blob":
            messagebox.showwarning(APP_NAME, "只能编辑文件，请选择一个文件。")
            return
        if e.get("size", 0) > 1024 * 1024:
            messagebox.showwarning(APP_NAME, "只支持编辑 1 MB 以内的文本文件。")
            return
        owner, name = self.repo["full_name"].split("/", 1)
        try:
            text = self.client.read_blob(owner, name, e["sha"]).decode("utf-8")
        except UnicodeDecodeError:
            messagebox.showwarning(APP_NAME, "这不是文本文件（可能是图片、压缩包等），无法在程序内编辑。\n可以在本地修改后用「上传」覆盖。")
            return

        win = tk.Toplevel(self)
        win.title("编辑  " + e["path"] + "  -  " + self.repo["full_name"])
        win.geometry("820x560")
        win.configure(bg=C["card"])
        tk.Label(win, text=e["path"], bg=C["card"], fg=C["muted"], font=FONT_B, anchor="w").pack(fill="x", padx=14, pady=(10, 6))
        editor = tk.Text(win, undo=True, font=("Consolas", 10), bd=0, bg="#FBFBFC", fg=C["text"], padx=12, pady=8,
                         insertbackground=C["text"])
        editor.pack(fill="both", expand=True, padx=14)
        editor.insert("1.0", text)
        bar = tk.Frame(win, bg=C["card"])
        bar.pack(fill="x", padx=14, pady=10)
        tk.Label(bar, text="修改后保存会提交到分支 " + self.repo["default_branch"], bg=C["card"],
                 fg=C["muted"], font=FONT_SM).pack(side="left")
        self.button(bar, "取消", win.destroy).pack(side="right", padx=6)
        self.button(bar, "保存并提交", lambda: self._save_edit(win, e, editor.get("1.0", "end-1c")), primary=True).pack(side="right")

    def _save_edit(self, win, entry, text):
        msg = simpledialog.askstring("提交信息", "提交信息：", parent=win, initialvalue="Update " + entry["path"])
        if msg is None:
            return
        tmp = Path(tempfile.mkdtemp(prefix="ghsync_edit_")) / Path(entry["path"]).name
        tmp.write_bytes(text.encode("utf-8"))
        owner, name = self.repo["full_name"].split("/", 1)
        win.destroy()
        self._run(lambda: self.client.upload(owner, name, self.repo["default_branch"], [(str(tmp), entry["path"])],
                                             msg or "Update " + entry["path"], self.log_thread),
                  "保存 " + entry["path"], lambda c: (self.log("提交 %s" % c["sha"][:10]), self.load_tree()))


def main():
    import argparse
    parser = argparse.ArgumentParser(description=APP_NAME)
    parser.add_argument("--check", action="store_true", help="只读检查：验证令牌并列出最近 5 个仓库")
    parser.add_argument("--selftest", action="store_true", help="完整自检（会新建并删除一个临时私有仓库，需要 delete_repo 权限）")
    parser.add_argument("--smoke", action="store_true", help="启动界面后自动退出，用于安装检查")
    parser.add_argument("--site-check", action="store_true", help="启动模拟网页并请求首页后退出（用于打包检查）")
    parser.add_argument("--version", action="store_true", help="显示版本号后退出")
    parser.add_argument("--check-update", action="store_true", help="查询并显示最新发布的版本号后退出")
    parser.add_argument("--page", default="repos", help="启动后显示的页面：repos / upload / browse / settings")
    parser.add_argument("--screenshot", help="启动后截取窗口画面保存到指定 PNG（用于检查界面）")
    args = parser.parse_args()
    if args.version:
        print("%s v%s" % (APP_NAME, APP_VERSION))
        sys.exit(0)
    if args.check_update:
        state_text = {"update": "有新版本可用", "latest": "已是最新版本", "ahead": "当前版本尚未发布",
                      "unknown": "无法比较版本号", "unreleased": "更新来源还没有发布版本"}
        try:
            info = describe_update(fetch_latest_version(token=load_token()))
        except GitHubError as exc:
            print("检查更新失败：%s" % exc)
            sys.exit(1)
        print("当前版本：v%s" % APP_VERSION)
        print("最新版本：" + ("v" + info["version"] if info["version"] else "尚未发布"))
        print("发布页面：" + info["url"])
        print("状态：" + state_text[info["state"]])
        sys.exit(0)
    token = load_token() or token_from_gh()
    if args.check or args.selftest:
        if not token:
            print("未找到令牌：请先运行程序保存令牌，或执行 gh auth login。")
            sys.exit(2)
        client = GitHubClient(token)
        if args.check:
            u = client.get_user()
            print("连接成功：%s（%s）" % (u["login"], u.get("name") or "无昵称"))
            for r in client.list_repos()[:5]:
                print("  %-40s [%s]" % (r["full_name"], "私有" if r["private"] else "公开"))
        else:
            client.selftest()
        sys.exit(0)
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)  # 高分屏下文字清晰
    except Exception:  # noqa: BLE001
        pass
    if args.site_check:
        client = GitHubClient(token)
        repo = client.get_repo(*UPDATE_REPO.split("/"))  # 用软件自己的仓库检查模拟网页
        site = ghweb.RepoSite(lambda: (client, repo))
        base = site.start()
        import urllib.request
        for path in ("/", "/profile", "/blob/README.md", "/edit/README.md"):
            r = urllib.request.urlopen(base + path, timeout=60)
            print(path, r.status, len(r.read()))
        sys.exit(0)
    app = App(token)
    app.show_page(args.page)
    if args.smoke:
        app.after(1500, app.destroy)
    if args.screenshot:
        def shot():
            app.update_idletasks()
            x, y = app.winfo_rootx(), app.winfo_rooty()
            w, h = app.winfo_width(), app.winfo_height()
            app.update()
            from PIL import ImageGrab
            ImageGrab.grab(bbox=(x, y, x + w, y + h)).save(args.screenshot)
            app.destroy()
        app.after(3500, shot)
    app.mainloop()


if __name__ == "__main__":
    main()
