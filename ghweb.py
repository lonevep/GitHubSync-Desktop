# -*- coding: utf-8 -*-
"""
模拟 GitHub 网页：在本机启动一个仅限本机访问的小网站，用接近 github.com 的页面样式
展示当前连接的仓库（文件列表、文件夹、文件、README 渲染），并提供 README 在线编辑 / 预览。
只使用 Python 标准库 + markdown + pygments。
"""
import base64
import html
import json
import posixpath
import re
import threading
import tempfile
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import markdown
import pygments
import pygments.formatters
import pygments.lexers

README_NAMES = ("README.md", "README.markdown", "README.txt", "README")
TEXT_EXT = {".md", ".markdown", ".txt", ".py", ".js", ".ts", ".json", ".yml", ".yaml", ".html", ".css", ".java",
            ".c", ".cpp", ".h", ".hpp", ".cs", ".go", ".rs", ".rb", ".php", ".sh", ".bat", ".ps1", ".toml",
            ".ini", ".cfg", ".conf", ".xml", ".svg", ".sql", ".rs", ".kt", ".swift", ".m", ".r", ".lua", ".vue"}
IMG_EXT = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".ico", ".bmp"}

CSS = """
:root{--fg:#1f2328;--muted:#59636e;--border:#d1d9e0;--soft:#f6f8fa;--accent:#0969da;--green:#1f883d;--canvas:#ffffff}
*{box-sizing:border-box}
body{margin:0;color:var(--fg);background:var(--canvas);font:14px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI","Noto Sans","Microsoft YaHei",Helvetica,Arial,sans-serif}
a{color:var(--accent);text-decoration:none}a:hover{text-decoration:underline}
.container{max-width:1280px;margin:0 auto;padding:0 24px}
.topbar{background:#1f2328;color:#fff;font-size:13px}.topbar .container{display:flex;align-items:center;height:48px;gap:18px}
.topbar .logo{font-weight:600;font-size:15px}.topbar a{color:#fff;opacity:.85}.topbar a:hover{opacity:1;text-decoration:none}
.topbar .search{flex:1;max-width:560px;border:1px solid #6e7681;border-radius:6px;padding:4px 10px;color:#c9d1d9;opacity:.8}
.repo-head{padding:20px 0 0;border-bottom:1px solid var(--border)}
.path{font-size:20px;font-weight:400;display:flex;align-items:center;gap:6px;margin-bottom:8px}
.path a{color:var(--accent)}.path .sep{color:var(--muted)}
.label{font-size:12px;font-weight:500;border:1px solid var(--border);border-radius:2em;padding:0 7px;color:var(--muted);margin-left:8px}
.actions{display:flex;gap:8px;margin-left:auto;align-items:center}
.btn{display:inline-block;border:1px solid var(--border);border-radius:6px;padding:3px 10px;font-size:12px;font-weight:500;color:var(--fg);background:#f6f8fa;background-image:linear-gradient(#f9fafb,#f3f4f6)}
.btn.green{background:#1f883d;background-image:linear-gradient(#2ea043,#1f883d);color:#fff;border-color:#1f883d}
.tabs{display:flex;gap:4px;margin-top:14px}.tab{padding:8px 14px 10px;color:var(--fg);display:flex;gap:6px;align-items:center;border:1px solid transparent;border-bottom:none;border-radius:6px 6px 0 0;margin-bottom:-1px}
.tab .count{background:#eaeef2;border-radius:2em;padding:0 6px;font-size:12px}.tab.active{border-color:var(--border);background:var(--canvas);font-weight:600}
.tab.active .count{background:#0000000d}
.main{display:flex;gap:24px;padding:20px 0 40px}.files{flex:1;min-width:0}
.box{border:1px solid var(--border);border-radius:6px;overflow:hidden}
.box-head{background:var(--soft);border-bottom:1px solid var(--border);padding:8px 16px;display:flex;align-items:center;gap:10px;font-size:13px}
.box-head .branch{font-weight:500}.box-head .right{margin-left:auto;display:flex;gap:8px}
.commit{display:flex;align-items:center;gap:8px;padding:8px 16px;font-size:13px;border-bottom:1px solid var(--border);color:var(--fg)}
.commit .msg{font-weight:600;color:var(--fg)}.commit .oid{color:var(--muted);font-family:ui-monospace,SFMono-Regular,Consolas,monospace;font-size:12px}
.avatar{width:20px;height:20px;border-radius:50%;background:#ddf4ff;color:#0969da;display:inline-flex;align-items:center;justify-content:center;font-weight:600;font-size:11px}
table{width:100%;border-collapse:collapse}
tr{border-top:1px solid var(--border)}tr:hover td{background:var(--soft)}
td{padding:6px 16px 6px 8px;vertical-align:middle}.icon{width:16px;padding-left:16px}
td.name{color:var(--accent);width:34%}td.msg{color:var(--muted)}td.time{color:var(--muted);text-align:right;width:120px;font-size:12px;white-space:nowrap}
.dir{color:#57606a;font-weight:500}
.uplink{color:var(--accent)}
.readme-head{display:flex;align-items:center;gap:6px;margin-top:22px}
.readme{padding:8px 36px 36px}
/* markdown-body (approximation of GitHub's) */
.md{font-size:16px;line-height:1.5;word-wrap:break-word}
.md>:first-child{margin-top:0!important}.md>:last-child{margin-bottom:0!important}
.md h1,.md h2{padding-bottom:.3em;border-bottom:1px solid #d8dee4;margin-top:24px;margin-bottom:16px;font-weight:600;line-height:1.25}
.md h1{font-size:2em}.md h2{font-size:1.5em}.md h3{font-size:1.25em}.md h4{font-size:1em}.md h5{font-size:.875em}.md h6{font-size:.85em;color:#59636e}
.md p,.md ul,.md ol,.md blockquote,.md table,.md pre,.md details{margin:0 0 16px}
.md ul,.md ol{padding-left:2em}.md li+li{margin-top:.25em}
.md code{font:85% ui-monospace,SFMono-Regular,"Segoe UI Mono",Consolas,monospace;background:#f6f8faaa;border-radius:6px;padding:.2em .4em;margin:0;font-size:85%}
.md pre{background:#f6f8fa;border-radius:6px;padding:16px;overflow:auto;line-height:1.45}
.md pre code{background:transparent;padding:0;font-size:100%}
.md blockquote{color:#59636e;border-left:.25em solid #d0d7de;padding:0 1em}
.md table{border-collapse:collapse;border-spacing:0;display:block;overflow:auto;width:max-content;max-width:100%}
.md table th,.md table td{border:1px solid #d8dee4;padding:6px 13px}.md table tr{background:#fff;border-top:1px solid #d8dee4}
.md table tr:nth-child(2n){background:#f6f8fa}.md img{max-width:100%;box-sizing:content-box;background:#fff;border-radius:4px}
.md hr{height:.25em;background:#d8dee4;border:0;margin:24px 0}.md a{color:#0969da}
.md h1 .anchor,.md h2 .anchor{float:left;line-height:1;margin-left:-20px;padding-right:4px}
.blob{padding:16px;border:1px solid var(--border);border-radius:6px;margin-top:16px;background:#fff}
.blob pre{margin:0;white-space:pre-wrap;word-break:break-all;font:13px/1.5 ui-monospace,SFMono-Regular,Consolas,"Liberation Mono",monospace}
.blob .ln{display:inline-block;width:3em;color:#8c959f;text-align:right;margin-right:1.2em;user-select:none}
.bin{padding:40px;text-align:center;color:var(--muted)}
.notice{border:1px solid #d4a72c;background:#fff8c5;border-radius:6px;padding:10px 16px;margin:16px 0;font-size:13px}
/* profile 个人主页 */
.profile{display:flex;gap:28px;padding:24px 0 40px}
.profile .side{width:296px;flex-shrink:0}
.pavatar{width:100%;aspect-ratio:1;border-radius:50%;border:1px solid var(--border);background:#eaeef2;object-fit:cover}
.pname{font-size:24px;font-weight:600;margin-top:12px;line-height:1.2}
.plogin{font-size:20px;color:var(--muted);font-weight:300}
.pbio{margin-top:12px}
.pmeta{margin-top:14px;color:var(--muted);font-size:13px;display:grid;gap:6px}
.pmeta b{color:var(--fg);font-weight:600}
.pfollow{margin-top:12px;color:var(--muted);font-size:14px}
.pfollow a{color:var(--accent)}
.sect{font-size:16px;font-weight:600;border-bottom:1px solid var(--border);padding-bottom:8px;margin:30px 0 16px;display:flex;align-items:center;gap:8px}
.sect .sub{font-size:12px;font-weight:400;color:var(--muted)}
.cards{display:grid;grid-template-columns:repeat(2,1fr);gap:16px}
.rcard{border:1px solid var(--border);border-radius:6px;padding:16px}
.rcard a{font-weight:600}
.rcard p{color:var(--muted);font-size:13px;margin:8px 0 0;min-height:2.6em}
.rcard .langs{margin-top:10px;font-size:12px;color:var(--muted);display:flex;gap:14px}
.dot{display:inline-block;width:10px;height:10px;border-radius:50%;margin-right:4px;vertical-align:-1px;background:#8b949e}
.hintbox{border:1px dashed var(--border);border-radius:6px;padding:18px;color:var(--muted);font-size:13px;line-height:1.7}
.gallery{display:grid;grid-template-columns:repeat(2,1fr);gap:16px}
.gcard{border:1px solid var(--border);border-radius:6px;overflow:hidden}
.gcard .ghead{background:var(--soft);border-bottom:1px solid var(--border);padding:8px 14px;font-size:13px;display:flex;align-items:center;gap:8px}
.gcard .ghead .cat{color:var(--muted);font-size:12px;border:1px solid var(--border);border-radius:2em;padding:0 8px}
.gcard .gbody{padding:14px}
.gcard .gbody .md{font-size:14px}
.editor select{border:1px solid var(--border);border-radius:6px;padding:4px 6px;font-size:12px;background:#fff;color:#1f2328;max-width:240px}
.imgfail{display:inline-block;border:1px dashed var(--border);color:var(--muted);font-size:12px;padding:4px 10px;border-radius:6px;margin:2px 0}
/* editor */
.editor{display:grid;grid-template-columns:1fr 1fr;gap:0;border:1px solid var(--border);border-radius:6px;margin-top:16px;overflow:hidden}
.editor textarea{width:100%;height:62vh;border:0;resize:none;padding:16px;font:13px/1.5 ui-monospace,Consolas,monospace;outline:none;background:#fff;color:#1f2328}
.editor .pane{border-left:1px solid var(--border);padding:16px;overflow:auto;height:62vh}
.editor .bar{grid-column:1/-1;display:flex;gap:8px;align-items:center;background:var(--soft);border-bottom:1px solid var(--border);padding:8px 12px;font-size:13px}
.editor input[type=text]{border:1px solid var(--border);border-radius:6px;padding:4px 8px;font:13px inherit;min-width:220px}
.tool{border:1px solid var(--border);background:#fff;border-radius:6px;padding:3px 8px;font-size:12px;cursor:pointer;color:#1f2328}
.status{margin-left:auto;font-size:12px;color:var(--muted)}
.cm{padding:12px 0}
"""

ICON_DIR = ('<svg viewBox="0 0 16 16" width="16" height="16" fill="#54aeff"><path d="M1.75 1h5.5c.4 0 .75.34.75.75V3h5.25c.97 0 '
            '1.75.78 1.75 1.75v7.5A1.75 1.75 0 0 1 13.25 14H2.75A1.75 1.75 0 0 1 1 12.25V1.75C1 1.34 1.34 1 1.75 1Z"/></svg>')
ICON_FILE = ('<svg viewBox="0 0 16 16" width="16" height="16" fill="#57606a"><path d="M2 1.75C2 .78 2.78 0 3.75 0h5.59c.47 0 .92.18 1.25.5l3.41 '
             '3.41c.32.33.5.78.5 1.25v9.09c0 .97-.78 1.75-1.75 1.75H3.75A1.75 1.75 0 0 1 2 14.25Zm8.5 0V4.5h2.75L10.5 1.75Z"/></svg>')


def esc(s):
    return html.escape(str(s), quote=True)


class RepoSite:
    """保存当前连接状态，并在后台线程提供 http://127.0.0.1:<port>/ 服务。"""

    def __init__(self, get_state):
        self.get_state = get_state          # -> (client, repo) 或 (None, None)
        self.cache = {}                     # 目录路径 -> 子条目列表
        self.owner_repo = None
        self.server = None
        self.base = ""
        self._lock = threading.Lock()

    def start(self):
        """启动本机网站（仅 127.0.0.1 可访问），返回地址。重复调用无副作用。"""
        if self.server:
            return self.base
        site = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                self._handle("GET")

            def do_POST(self):
                self._handle("POST")

            def _send(self, body, status=200, ctype="text/html; charset=utf-8"):
                data = body if isinstance(body, bytes) else body.encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(data)

            def _handle(self, method):
                try:
                    dispatch(self, method)
                except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                    pass
                except Exception as exc:  # noqa: BLE001
                    try:
                        self._send(page_error(exc), 500)
                    except Exception:  # noqa: BLE001
                        pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.site = self  # type: ignore[attr-defined]
        self.server.daemon_threads = True
        self.base = "http://127.0.0.1:%d" % self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        return self.base

    def url(self, path="/"):
        return self.base + path

    # -- 仓库数据 ---------------------------------------------------------------
    def state(self):
        client, repo = self.get_state()
        if not client or not repo:
            raise RuntimeError("尚未连接仓库")
        if (client, repo["full_name"]) != self.owner_repo:
            self.cache.clear()
            self.owner_repo = (client, repo["full_name"])
        return client, repo

    def children(self, path=""):
        """某目录下的直接子条目，目录排前面。"""
        client, repo = self.state()
        if path not in self.cache:
            if "" not in self.cache:
                entries = client.list_tree(self.owner_repo[1].split("/")[0], self.owner_repo[1].split("/")[1],
                                           repo["default_branch"])
                by_dir = {}
                for e in entries:
                    d, _ = posixpath.split(e["path"])
                    by_dir.setdefault(d, []).append(e)
                self.cache.update(by_dir)
            self.cache.setdefault(path, [])
        return sorted(self.cache[path], key=lambda e: (e["type"] != "tree", e["path"].lower()))

    def find(self, path):
        client, repo = self.state()
        parts = path.strip("/").split("/") if path.strip("/") else []
        for i in range(len(parts)):
            hit = next((e for e in self.children("/".join(parts[:i])) if e["path"] == "/".join(parts[:i + 1])), None)
            if not hit:
                return None
        return hit

    def read(self, entry):
        client, repo = self.state()
        return client.read_blob(self.owner_repo[1].split("/")[0], self.owner_repo[1].split("/")[1], entry["sha"])

    def readme_in(self, path=""):
        for name in README_NAMES:
            hit = next((e for e in self.children(path) if e["type"] == "blob" and e["path"] == posixpath.join(path, name)), None)
            if hit:
                return hit
        return None

    def head_commit(self):
        client, repo = self.state()
        owner, name = self.owner_repo[1].split("/")
        data = client.get("/repos/%s/%s/commits" % (owner, name), sha=repo["default_branch"], per_page="1")
        return data[0] if data else None


# -- 页面 ------------------------------------------------------------------------
IMG_FAIL_JS = ("<script>(function(){function mark(im){var sp=document.createElement('span');sp.className='imgfail';"
               "sp.textContent='\u26a0 \u8be5\u56fe\u7247\u670d\u52a1\u5728\u4f60\u7684\u7f51\u7edc\u4e0b\u65e0\u6cd5\u76f4\u8fde\uff08GitHub \u7f51\u9875\u4e0a\u901a\u5e38\u4ecd\u53ef\u663e\u793a\uff09';im.replaceWith(sp);}"
               "function scan(){document.querySelectorAll('.md img').forEach(function(im){"
               "if(im.complete&&im.naturalWidth===0){mark(im);}else{im.addEventListener('error',function(){mark(im);});}});}"
               "if(document.readyState==='loading'){document.addEventListener('DOMContentLoaded',scan);}else{scan();}"
               "window.__scanImgs=scan;})();</script>")


def page_shell(title, body, site_base="/"):
    return ("<!doctype html><html lang='zh-CN'><head><meta charset='utf-8'><title>%s · GitHub Sync 模拟</title>"
            "<style>%s</style></head><body>%s%s</body></html>" % (esc(title), CSS, body, IMG_FAIL_JS))


def page_error(exc):
    return page_shell("出错了", "<div class='container'><div class='notice'>无法显示：%s<br>请回到 GitHub Sync 程序确认已连接仓库，然后刷新本页。</div>"
                       "<p><a href='/'>返回仓库首页</a></p></div>" % esc(exc))


def topbar(title):
    return ("<header class='topbar'><div class='container'><span class='logo'>◉ GitHub Sync</span>"
            "<span class='search'>模拟 GitHub 网页 · 仅在本机显示，数据来自真实的 %s</span>"
            "<a href='/profile'>个人主页</a><a href='/'>仓库首页</a><a href='/edit/README.md'>新建 / 编辑 README</a></div></header>" % esc(title))


def repo_header(site, repo, active="code"):
    owner, name = repo["full_name"].split("/")
    back = ("<div class='repo-head'><div class='container'><div class='path'><a href='/'>%s</a><span class='sep'>/</span>"
            "<a href='/'><b>%s</b></a><span class='label'>%s</span>"
            "<div class='actions'><span class='btn'>☆ Star &nbsp;%d</span><span class='btn'>⑂ Fork &nbsp;%d</span>"
            "<span class='btn'>≡ Watch &nbsp;%d</span></div></div>"
            "<nav class='tabs'><a class='tab%s' href='/'>⌥ Code</a><a class='tab'>○ Issues</a><a class='tab'>⇅ Pull requests</a>"
            "<a class='tab'>▸ Actions</a><a class='tab'>▤ Projects</a><a class='tab'>ⓘ Security</a></nav></div></div>"
            % (esc(owner), esc(name), "私有" if repo["private"] else "公开", repo.get("stargazers_count", 0),
               repo.get("forks_count", 0), repo.get("watchers_count", 0) or repo.get("stargazers_count", 0),
               " active" if active == "code" else ""))
    return back


def file_table(site, path=""):
    rows = []
    if path:
        parent = posixpath.dirname(path)
        rows.append("<tr><td class='icon'>%s</td><td class='name'><a class='uplink' href='%s'>..<span class='dir'></span></a></td>"
                    "<td class='msg'></td><td class='time'></td></tr>" % (ICON_DIR, "/tree/" + parent))
    for e in site.children(path):
        is_dir = e["type"] == "tree"
        href = "/tree/" + e["path"] if is_dir else "/blob/" + e["path"]
        name = posixpath.basename(e["path"])
        if is_dir:
            rows.append("<tr><td class='icon'>%s</td><td class='name'><a class='dir' href='%s'>%s</a></td>"
                        "<td class='msg'></td><td class='time'></td></tr>" % (ICON_DIR, esc(href), esc(name)))
        else:
            size = e.get("size", 0)
            rows.append("<tr><td class='icon'>%s</td><td class='name'><a href='%s'>%s</a></td><td class='msg'></td>"
                        "<td class='time'>%s</td></tr>" % (ICON_FILE, esc(href), esc(name),
                                                          "%.1f KB" % (size / 1024) if size >= 1024 else "%d B" % size))
    head = site.head_commit()
    if head:
        msg = head["commit"]["message"].splitlines()[0]
        who = (head.get("author") or {}).get("login") or head["commit"]["author"]["name"]
        when = head["commit"]["author"]["date"][:10].replace("-", "/")
        commit = ("<div class='commit'><span class='avatar'>%s</span><a class='msg' href='#'>%s</a>"
                  "<span class='oid'>%s</span><span style='color:#59636e'>&nbsp;· %s 于 %s 提交</span>"
                  "<a class='right' style='margin-left:auto' href='#'>◷ 历史记录</a></div>"
                  % (esc(who[:1].upper()), esc(msg), esc(head["sha"][:7]), esc(who), esc(when)))
    else:
        commit = "<div class='commit'>这个仓库还没有提交</div>"
    return ("<div class='box'>%s<table>%s</table></div>" % (commit, "".join(rows)))


def render_markdown(text, base_dir=""):
    body = markdown.markdown(text, extensions=["fenced_code", "tables", "sane_lists", "toc"])
    # 相对链接 / 图片指向本站的路由
    def fix(m):
        url = m.group(2)
        if re.match(r"^(https?:|mailto:|#|data:)", url):
            return m.group(0)
        url = posixpath.normpath(posixpath.join(base_dir, url)) if base_dir else url
        kind = "raw" if m.group(1) == "src" else "blob"
        return '%s="/%s/%s"' % (m.group(1), kind, esc(url.lstrip("/")))
    body = re.sub(r'(src|href)="([^"]+)"', fix, body)
    # raw.githubusercontent.com 的图片改写到本站 /ext 代理（经 GitHub API 获取，绕开被屏蔽的域名）
    body = re.sub(r'src="https://raw\.githubusercontent\.com/([^/"]+)/([^/"]+)/([^/"]+)/([^"]+)"',
                  lambda m: 'src="/ext/%s/%s/%s/%s"' % m.groups(), body)
    # 其余外部图片统一改走本机 /img 代理（readme-typing-svg 等第三方服务在部分网络下无法直连，
    # GitHub 网页上则由官方图片代理加载；经代理后预览排版与实际显示一致）
    # 注意 markdown 引擎已把 & 转义为 &amp;，须先反转义还原真实 URL，否则参数错乱
    body = re.sub(r'src="(https?://[^"]+)"',
                  lambda m: 'src="/img?url=%s"' % urllib.parse.quote(html.unescape(m.group(1)), safe=""), body)
    return body


# -- 外部图片代理：服务端取图并缓存，浏览器不再直连第三方服务 --------------------
_IMG_SESSION = None
_IMG_CACHE = {}  # url -> (bytes, content_type, timestamp)

def _img_session():
    global _IMG_SESSION
    if _IMG_SESSION is None:
        try:
            import github_sync as _gs
            _IMG_SESSION = _gs.new_session()  # 复用 Windows 证书信任，不带任何 GitHub 凭据
        except Exception:  # noqa: BLE001
            import requests as _rq
            _IMG_SESSION = _rq.Session()
        _IMG_SESSION.headers["User-Agent"] = "GitHubSync-Preview/1.0"
    return _IMG_SESSION


def fetch_external_image(url):
    """经服务端获取第三方图片，带 10 分钟内存缓存；失败抛异常。"""
    import time
    cached = _IMG_CACHE.get(url)
    if cached and time.time() - cached[2] < 600:
        return cached[0], cached[1]
    if not re.match(r"^https?://", url):
        raise ValueError("仅支持 http/https 图片地址")
    resp = _img_session().get(url, timeout=30)
    ctype = resp.headers.get("Content-Type", "").split(";")[0].strip() or "image/png"
    if resp.status_code != 200 or not ctype.startswith("image/"):
        raise ValueError("服务返回 %s %s" % (resp.status_code, ctype or "无类型"))
    if len(_IMG_CACHE) > 200:
        _IMG_CACHE.clear()
    _IMG_CACHE[url] = (resp.content, ctype, time.time())
    return resp.content, ctype


def page_tree(site, path=""):
    client, repo = site.state()
    site.children(path)
    readme = site.readme_in(path)
    body = topbar(repo["full_name"]) + repo_header(site, repo)
    parts = "<div class='main files'><div class='files'>"
    parts += "<div class='cm'><a class='btn' href='#'>⎇ %s</a> <a class='btn' href='#'>⑂ %d 个分支</a> <a class='btn' href='#'>▣ %d 个标签</a></div>" % (
        esc(repo["default_branch"]), repo.get("open_branches", 0) or 1, 0)
    parts += ("<div class='cm' style='display:flex;gap:8px;align-items:center'><a class='btn green' href='/edit/%s'>✎ 新建文件</a>"
              "<a class='btn' href='#'>⇩ Add file</a><a class='btn green' href='#'>▽ Code</a></div>" % esc(posixpath.join(path, "README.md")))
    parts += file_table(site, path)
    if readme:
        text = site.read(readme).decode("utf-8", errors="replace")
        parts += ("<div class='readme-head'><a class='btn' href='/edit/%s'>✎ 编辑 %s</a></div>"
                  "<div class='box'><div class='box-head'><b>%s</b></div><article class='readme md'>%s</article></div>"
                  % (esc(readme["path"]), esc(posixpath.basename(readme["path"])), esc(posixpath.basename(readme["path"])),
                     render_markdown(text, path)))
    else:
        parts += ("<div class='readme-head'><a class='btn' href='/edit/%s'>✎ 新建 README.md</a></div>"
                  "<div class='notice'>这个目录还没有 README 文件。点击上方按钮即可在本地创作并预览，满意后再提交到仓库。</div>"
                  % esc(posixpath.join(path, "README.md")))
    parts += "</div></div>"
    return page_shell(repo["full_name"], body + parts)


def page_blob(site, entry):
    client, repo = site.state()
    data = site.read(entry)
    path, ext = entry["path"], posixpath.splitext(entry["path"])[1].lower()
    body = topbar(repo["full_name"]) + repo_header(site, repo)
    crumbs = "<a href='/'>%s</a><span class='sep'>/</span>" % esc(repo["full_name"])
    acc = ""
    for part in path.split("/")[:-1]:
        acc = posixpath.join(acc, part)
        crumbs += "<a href='/tree/%s'>%s</a><span class='sep'>/</span>" % (esc(acc), esc(part))
    crumbs += "<b>%s</b>" % esc(posixpath.basename(path))
    bar = ("<div class='box-head' style='border-radius:6px 6px 0 0'><a class='btn' href='#'>⎇ %s</a><span>%d 行</span>"
           "<div class='right'><a class='btn' href='/edit/%s'>✎ 编辑</a><a class='btn' href='/raw/%s'>⇩ Raw</a>"
           "<a class='btn' href='#'>ublame</a></div></div>" % (esc(repo["default_branch"]), 0, esc(path), esc(path)))
    if ext in IMG_EXT:
        inner = "<div class='blob' style='text-align:center'><img src='/raw/%s' alt='%s'></div>" % (esc(path), esc(path))
    elif ext == ".md" or ext == ".markdown":
        inner = ("<div class='box-head'><b>%s</b></div><article class='readme md'>%s</article>"
                 % (esc(posixpath.basename(path)), render_markdown(data.decode("utf-8", errors="replace"), posixpath.dirname(path))))
    elif b"\x00" in data[:8000]:
        inner = "<div class='bin'>二进制文件，无法在此显示。<br><a href='/raw/%s'>下载原始文件</a>（%s）</div>" % (esc(path), esc(fmt_bytes(len(data))))
    else:
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            inner = "<div class='bin'>无法识别的文件编码，<a href='/raw/%s'>下载查看</a></div>" % esc(path)
            text = None
        if text is not None:
            try:
                code = pygments.highlight(text, pygments.lexers.get_lexer_for_filename(path, stripnl=False),
                                          pygments.formatters.HtmlFormatter(nowrap=True))
            except Exception:  # noqa: BLE001
                code = esc(text)
            lines = code.split("\n")
            numbered = "".join("<span class='ln'>%d</span>%s\n" % (i, ln) for i, ln in enumerate(lines, 1))
            inner = "<div class='blob'><pre>%s</pre></div>" % numbered
            bar = bar.replace("<span>0 行</span>", "<span>%d 行</span>" % len(lines))
    return page_shell(path, body + "<div class='container'><div class='cm' style='font-size:16px'>%s</div>%s<div class='box'>%s</div></div>"
                      % (crumbs, bar, inner))


def fmt_bytes(n):
    for u in ("B", "KB", "MB", "GB"):
        if n < 1024:
            return "%d %s" % (n, u)
        n /= 1024
    return "%.1f TB" % n


def page_edit(site, path):
    _, repo = site.state()
    existing = site.find(path)
    initial = site.read(existing).decode("utf-8", errors="replace") if existing and existing["type"] == "blob" else TEMPLATE
    branch = repo["default_branch"]
    owner = repo["full_name"].split("/")[0]
    body = topbar(repo["full_name"]) + repo_header(site, repo)
    body += ("<div class='container'><div class='cm'><a href='/'>%s</a> / <b>%s</b> %s</div>" % (esc(repo["full_name"]), esc(path),
             "<span class='label'>编辑</span>" if existing else "<span class='label'>新建</span>"))
    preset_opts = "".join("<option value='%d'>%s</option>" % (i, esc(name)) for i, (_, name, _) in enumerate(PRESETS))
    snippet_opts = []
    for cat in ("徽章", "卡片", "动效", "排版"):
        items = [(i, name) for i, (c, name, _) in enumerate(SNIPPETS) if c == cat]
        if items:
            snippet_opts.append("<optgroup label='%s'>%s</optgroup>" % (
                esc(cat), "".join("<option value='%d'>%s</option>" % (i, esc(name)) for i, name in items)))
    snippet_opts = "".join(snippet_opts)
    body += ("<form class='editor' id='f' onsubmit='return false'>"
             "<div class='bar'>路径 <input type='text' id='path' value='%s'> 分支 <b>%s</b>"
             "<span class='status' id='status'></span></div>"
             "<textarea id='text' spellcheck='false'></textarea><div class='pane md' id='preview'></div>"
             "<div class='bar'><button type='button' class='tool' data-ins='## '>标题</button><button type='button' class='tool' data-ins='**粗体**'>粗体</button>"
             "<button type='button' class='tool' data-ins='`代码`'>行内代码</button><button type='button' class='tool' data-ins='```\n代码\n```'>代码块</button>"
             "<button type='button' class='tool' data-ins='- 列表项'>列表</button><button type='button' class='tool' data-ins='[链接文字](https://)'>链接</button>"
             "<button type='button' class='tool' data-ins='![图片说明](图片路径)'>图片</button><button type='button' class='tool' data-ins='> 引用'>引用</button>"
             "<button type='button' class='tool' data-ins='| 列1 | 列2 |\n| --- | --- |\n| 内容 | 内容 |'>表格</button>"
             "<button type='button' class='tool' onclick='applyPreset()'>📄 应用模板</button>"
             "<select id='preset'><option value=''>模板预设…</option>%s</select>"
             "<span class='status'>右侧实时预览 · 左侧编辑</span>"
             "<select id='snippet'><option value=''>创意组件…</option>%s</select>"
             "<button type='button' class='tool' onclick='insertSnippet()'>✨ 插入组件</button>"
             "<button type='button' class='tool' onclick='saveLocal()'>⇩ 保存到本地</button>"
             "<button type='button' class='tool' onclick='commit()'>↑ 提交到 %s</button></div></form>"
             % (esc(path), esc(branch), preset_opts, snippet_opts, esc(branch)))
    preset_md = [fill_placeholders(md, owner) for _, _, md in PRESETS]
    snippet_md = [fill_placeholders(md, owner) for _, _, md in SNIPPETS]
    script = ("<script>const INITIAL=" + json.dumps(initial).replace("</", "<\\/") + ";"
              "const PRESET_MD=" + json.dumps(preset_md).replace("</", "<\\/") + ";"
              "const SNIPPET_MD=" + json.dumps(snippet_md).replace("</", "<\\/") + ";"
              "const t=document.getElementById('text'),p=document.getElementById('preview'),st=document.getElementById('status');"
              "t.value=INITIAL;let timer;"
              "function render(){st.textContent='正在渲染…';fetch('/api/render',{method:'POST',body:t.value})"
              ".then(r=>r.text()).then(h=>{p.innerHTML=h;st.textContent='';if(window.__scanImgs)window.__scanImgs();});}"
              "t.addEventListener('input',()=>{clearTimeout(timer);timer=setTimeout(render,250)});"
              "function insertAt(s){const a=t.selectionStart===null?t.value.length:t.selectionStart;"
              "const e=t.selectionEnd===null?a:t.selectionEnd;"
              "t.setRangeText(s,a,e,'end');t.focus();render();}"
              "document.querySelectorAll('.tool[data-ins]').forEach(b=>b.onclick=()=>{insertAt(b.dataset.ins);});"
              "function applyPreset(){const i=document.getElementById('preset').value;if(i==='')return;"
              "const md=PRESET_MD[+i];"
              "if(confirm('「确定」=替换全部内容；「取消」=追加到文末')){t.value=md;}else{insertAt('\\n\\n'+md+'\\n');}"
              "document.getElementById('preset').value='';}"
              "function insertSnippet(){const i=document.getElementById('snippet').value;if(i==='')return;"
              "insertAt('\\n\\n'+SNIPPET_MD[+i]+'\\n');document.getElementById('snippet').value='';}"
              "const q=new URLSearchParams(location.search);"
              "if(q.get('snippet')!==null&&SNIPPET_MD[+q.get('snippet')]){insertAt('\\n\\n'+SNIPPET_MD[+q.get('snippet')]+'\\n');}"
              "function saveLocal(){const a=document.createElement('a');a.href=URL.createObjectURL(new Blob([t.value],{type:'text/markdown'}));"
              "a.download=document.getElementById('path').value.split('/').pop()||'README.md';a.click();st.textContent='已保存到本地下载';}"
              "function commit(){const msg=prompt('提交信息：','Update '+document.getElementById('path').value);if(msg===null)return;"
              "st.textContent='正在提交…';fetch('/api/commit',{method:'POST',headers:{'Content-Type':'application/json'},"
              "body:JSON.stringify({path:document.getElementById('path').value,content:t.value,message:msg})})"
              ".then(r=>r.json()).then(j=>{if(j.ok){st.textContent='提交成功 '+j.sha;setTimeout(()=>location='/',900)}else{st.textContent='失败：'+j.error}});}"
              "render();</script>")
    body += script
    return page_shell("编辑 " + path, body)


TEMPLATE = """# 项目名称

> 一句话介绍这个项目是做什么的。

## 功能

- 功能一
- 功能二
- 功能三

## 安装

```bash
git clone https://github.com/user/repo.git
```

## 使用说明

1. 第一步
2. 第二步

## 许可证

MIT
"""

# -- README 模板预设：编辑页可一键应用（替换全文或追加到末尾） --------------------
PRESETS = [
    ("project", "项目主页（默认模板）", TEMPLATE),
    ("profile", "个人主页 Profile README", """<div align="center">

<img src="{avatar}" width="120" style="border-radius:50%" alt="avatar"/>

# 你好，我是 {name} 👋

**{tagline}**

![访客](https://komarev.com/ghpvc/?username={user}&color=blueviolet&style=flat-square&label=访客)

</div>

## 🚀 关于我

- 🔭 正在做：……
- 🌱 正在学：……
- 💬 可以聊：……
- ⚡ 有趣的事实：……

## 🛠 技术栈

![技能](https://skillicons.dev/icons?i=python,js,ts,react,nodejs,git,github,docker&perline=8)

## 📊 GitHub 数据

![贡献热力图](https://ghchart.rshah.org/0969da/{user})
![连击](https://streak-stats.demolab.com?user={user}&theme=tokyonight)

## 📫 联系我

[![邮箱](https://img.shields.io/badge/邮箱-点击发送-red?style=flat-square&logo=gmail)](mailto:you@example.com)
"""),
    ("release", "发布日志 Release Notes", """# v1.0.0 · 2027-01-01

## ✨ 新功能

- 功能一（#12）
- 功能二

## 🐛 修复

- 修复某某场景下的问题

## 📦 下载

| 文件 | 说明 |
| --- | --- |
| setup.exe | 安装版 |
| portable.zip | 便携版 |

> 升级前请备份配置文件。
"""),
    ("tutorial", "教程 / 学习笔记", """# 教程标题

> 适用版本 / 前置知识说明。

## 目录

- [准备工作](#准备工作)
- [第一步](#第一步)

## 准备工作

| 需要 | 版本 | 备注 |
| --- | --- | --- |
| Python | ≥ 3.10 | 必需 |

## 第一步

```python
print("hello")
```

> ⚠️ 注意：……
"""),
    ("portfolio", "作品集 / 简历", """<div align="center">

# {name}

**一句话定位** · [主页](https://) · [邮箱](mailto:you@example.com)

</div>

## 💼 经历

| 时间 | 角色 | 成果 |
| --- | --- | --- |
| 2025 – 2026 | …… | …… |

## 🎯 精选项目

| 项目 | 亮点 |
| --- | --- |
| [项目 A](https://github.com/) | …… |
| [项目 B](https://github.com/) | …… |

## 🧰 技能

![技能](https://skillicons.dev/icons?i=python,ts,react,nodejs,docker&perline=6)
"""),
    ("docs", "使用文档", """# 使用文档

## 快速开始

```bash
pip install example
python -m example
```

## 配置

| 参数 | 默认值 | 说明 |
| --- | --- | --- |
| `--mode` | `auto` | 运行模式 |

## 常见问题

<details>
<summary><b>启动失败怎么办？</b></summary>

检查端口是否被占用……

</details>
"""),
    ("report", "数据分析报告", """# 数据分析报告

**分析周期**：2027-01-01 ~ 2027-01-31

## 结论摘要

1. ……
2. ……

## 数据概览

| 指标 | 本期 | 上期 | 环比 |
| --- | ---: | ---: | ---: |
| 访问量 | 1,024 | 980 | +4.5% |

![趋势](趋势图.png)

## 方法说明

<details>
<summary>统计口径</summary>

……

</details>
"""),
]

# -- 创意组件库：插入到光标处；{user}/{name}/{avatar} 会替换为当前账号信息 --------
SNIPPETS = [
    ("徽章", "技术栈徽章行", """![Python](https://img.shields.io/badge/Python-3776AB?style=for-the-badge&logo=python&logoColor=white)
![JavaScript](https://img.shields.io/badge/JavaScript-F7DF1E?style=for-the-badge&logo=javascript&logoColor=black)
![TypeScript](https://img.shields.io/badge/TypeScript-3178C6?style=for-the-badge&logo=typescript&logoColor=white)
![Node.js](https://img.shields.io/badge/Node.js-339933?style=for-the-badge&logo=nodedotjs&logoColor=white)
![Docker](https://img.shields.io/badge/Docker-2496ED?style=for-the-badge&logo=docker&logoColor=white)
![Git](https://img.shields.io/badge/Git-F05032?style=for-the-badge&logo=git&logoColor=white)"""),
    ("徽章", "社交联系徽章", """[![Bilibili](https://img.shields.io/badge/Bilibili-来找我-00A1D6?style=flat-square&logo=bilibili)](https://space.bilibili.com/)
[![知乎](https://img.shields.io/badge/知乎-关注我-0084FF?style=flat-square&logo=zhihu)](https://www.zhihu.com/)
[![邮箱](https://img.shields.io/badge/邮箱-发邮件-EA4335?style=flat-square&logo=gmail)](mailto:you@example.com)
[![博客](https://img.shields.io/badge/博客-我的文章-0969DA?style=flat-square&logo=hexo)](https://)"""),
    ("徽章", "仓库信息徽章", """![版本](https://img.shields.io/badge/版本-v1.0.0-blue?style=flat-square)
![许可证](https://img.shields.io/badge/许可证-MIT-green?style=flat-square)
![平台](https://img.shields.io/badge/平台-Windows%20%7C%20macOS%20%7C%20Linux-lightgrey?style=flat-square)
![状态](https://img.shields.io/badge/状态-积极维护-brightgreen?style=flat-square)"""),
    ("徽章", "技能图标墙", """![技能](https://skillicons.dev/icons?i=python,js,ts,react,vue,nodejs,git,github,docker,mysql,md,vscode&perline=12)"""),
    ("卡片", "贡献热力图", """![贡献热力图](https://ghchart.rshah.org/0969da/{user})

<!-- 换颜色：把 0969da 改成任意十六进制色值；这个服务在国内网络下也能直接加载 -->"""),
    ("卡片", "连续提交 Streak", """![Streak](https://streak-stats.demolab.com?user={user}&theme=tokyonight&hide_border=true&locale=zh_Hans)"""),
    ("卡片", "Star History 星标曲线", """![Star History](https://api.star-history.com/svg?repos={user}/{user}&type=Date)

<!-- repos 参数换成想展示的仓库，多个用 &  连接，如 repos=user/a&user=b -->"""),
    ("卡片", "动态数据徽章", """![关注者](https://img.shields.io/github/followers/{user}?style=for-the-badge&label=%E5%85%B3%E6%B3%A8%E8%80%85&color=0969da)
![Star](https://img.shields.io/github/stars/{user}?style=for-the-badge&label=Star&color=yellow)
![Fork](https://img.shields.io/github/forks/{user}?style=for-the-badge&label=Fork&color=green)
![公开仓库](https://img.shields.io/badge/dynamic/json?url=https%3A%2F%2Fapi.github.com%2Fusers%2F{user}&query=%24.public_repos&label=%E5%85%AC%E5%BC%80%E4%BB%93%E5%BA%93&style=for-the-badge&color=success)

<!-- 数字实时更新，由 shields.io 服务器代抓 GitHub 数据，国内网络可直接加载 -->"""),
    ("动效", "打字机横幅", """<!-- GitHub 网页上由官方图片代理显示；本程序预览时经内置图片代理加载 -->
![打字机](https://readme-typing-svg.demolab.com?font=Fira+Code&weight=600&size=24&pause=1000&color=36BCF7&center=true&vCenter=true&width=520&lines=Hello%2C+World!;欢迎来到我的主页;Keep+coding%2C+keep+curious)"""),
    ("动效", "贪吃蛇动画", """<!-- 前提：在与用户名同名的仓库里配置 Platane/snk 工作流（GitHub Actions 每日自动生成）。图片在 GitHub 网页上经其代理显示；本程序预览时经 GitHub API 代理加载 -->
![贪吃蛇](https://raw.githubusercontent.com/{user}/{user}/output/github-contribution-grid-snake.svg)
![贪吃蛇-暗色](https://raw.githubusercontent.com/{user}/{user}/output/github-contribution-grid-snake-dark.svg)"""),
    ("动效", "彩虹分割线", """![分割条](https://raw.githubusercontent.com/andreasbm/readme/master/assets/lines/rainbow.png)

<!-- 经典彩虹渐变分割线：GitHub 网页上由其图片代理加载；本程序预览时经 GitHub API 代理显示 -->"""),
    ("动效", "访客计数", """![访客](https://komarev.com/ghpvc/?username={user}&color=blueviolet&style=flat-square&label=访客)"""),
    ("排版", "居中自我介绍", """<div align="center">

<img src="{avatar}" width="120" style="border-radius:50%" alt="avatar"/>

### 你好，我是 {name} 👋

*一句话介绍自己*

</div>"""),
    ("排版", "折叠面板（收纳长内容）", """<details>
<summary><b>📖 点开查看详细内容</b></summary>

这里放详细说明、长截图、历史版本说明……

```text
折叠里的代码块也可以
```

</details>"""),
    ("排版", "双栏卡片布局", """| | |
| --- | --- |
| ![左卡：贡献热力图](https://ghchart.rshah.org/0969da/{user}) | ![右卡：连续提交](https://streak-stats.demolab.com?user={user}&theme=tokyonight&hide_border=true&locale=zh_Hans) |"""),
    ("排版", "进度条技能", """Python    ▓▓▓▓▓▓▓▓▓░░░░░░░░░░░ 80%
JavaScript▓▓▓▓▓▓▓░░░░░░░░░░░░░ 60%
设计      ▓▓▓▓▓░░░░░░░░░░░░░░░ 45%

<!-- 更漂亮的进度条可以用 shields：-->
![Python](https://img.shields.io/badge/Python-80%25-%233776AB?style=for-the-badge)"""),
]


def fill_placeholders(text, owner):
    """把模板里的 {user}/{name}/{avatar} 换成当前账号信息。"""
    return (text.replace("{user}", owner).replace("{name}", owner)
                .replace("{avatar}", "https://github.com/%s.png" % owner))


LANG_COLORS = {"Python": "#3572A5", "JavaScript": "#f1e05a", "TypeScript": "#3178c6", "HTML": "#e34c26",
               "CSS": "#563d7c", "Shell": "#89e051", "C": "#555555", "C++": "#f34b7d", "C#": "#178600",
               "Java": "#b07219", "Go": "#00ADD8", "Rust": "#dea584", "Vue": "#41b883", "Jupyter Notebook": "#DA5B0B"}


def page_profile(site):
    """仿 GitHub 个人主页：资料侧栏 + 仓库卡片 + 个人主页 README + 创意组件画廊。"""
    client, repo = site.state()
    user = client.get_user()
    login = user.get("login", "")
    name = user.get("name") or login
    try:
        repos = client.list_repos()
    except Exception:  # noqa: BLE001
        repos = []
    fav = sorted(repos, key=lambda r: (-(r.get("stargazers_count") or 0), str(r.get("pushed_at", "")), str(r.get("updated_at", ""))))[:6]
    meta = []
    if user.get("company"):
        meta.append("<span>🏢 %s</span>" % esc(user["company"]))
    if user.get("location"):
        meta.append("<span>📍 %s</span>" % esc(user["location"]))
    if user.get("blog"):
        meta.append("<span>🔗 <a href='%s'>%s</a></span>" % (esc(user["blog"]), esc(user["blog"])))
    meta.append("<span>🗓 加入于 %s</span>" % esc(str(user.get("created_at", ""))[:10]))

    body = topbar("个人主页")
    body += "<div class='container'><div class='profile'>"
    body += ("<div class='side'><img class='pavatar' src='%s' alt='avatar'/>"
             "<div class='pname'>%s</div><div class='plogin'>%s</div>"
             "<div class='pbio'>%s</div>"
             "<div class='pfollow'><b>%s</b> 位关注者 · <b>%s</b> 位关注中 · ★ <b>%s</b></div>"
             "<div class='pmeta'>%s</div></div>"
             % (esc(user.get("avatar_url") or ("https://github.com/" + login + ".png")),
                esc(name), esc(login), esc(user.get("bio") or "这个人很懒，什么都没有留下。"),
                user.get("followers", 0), user.get("following", 0),
                sum(r.get("stargazers_count") or 0 for r in repos), "".join(meta)))
    body += "<div class='main' style='flex-direction:column'><div style='flex:1;min-width:0'>"
    # 精选仓库卡片
    body += "<div class='sect'>📌 精选仓库 <span class='sub'>按 Star 与最近更新排序，共 %d 个仓库</span></div>" % len(repos)
    if fav:
        cards = []
        for r in fav:
            lang = r.get("language")
            dot = ("<span><span class='dot' style='background:%s'></span>%s</span>" % (LANG_COLORS.get(lang, "#8b949e"), esc(lang))) if lang else ""
            desc = r.get("description") or ""
            cards.append("<div class='rcard'><a href='#'>%s</a> <span class='label'>%s</span>"
                         "<p>%s</p><div class='langs'>%s<span>★ %d</span></div></div>"
                         % (esc(r["name"]), "私有" if r.get("private") else "公开",
                            esc(desc[:80] + ("…" if len(desc) > 80 else "")), dot, r.get("stargazers_count", 0)))
        body += "<div class='cards'>%s</div>" % "".join(cards)
    else:
        body += "<div class='hintbox'>还没有可显示的仓库。</div>"
    # 个人主页 README（存放在与用户名同名的仓库）
    body += "<div class='sect'>🏠 个人主页 README <span class='sub'>GitHub 的 Profile README：存放在与用户名同名的公开仓库里</span></div>"
    readme_html = None
    try:
        data = client.get("/repos/%s/%s/readme" % (login, login))
        text = base64.b64decode(data["content"]).decode("utf-8", errors="replace")
        readme_html = render_markdown(text)
    except Exception:  # noqa: BLE001  没有同名仓库或未公开
        pass
    if readme_html:
        body += "<div class='box'><div class='box-head'><b>%s / %s</b> · README.md</div><article class='readme md'>%s</article></div>" % (
            esc(login), esc(login), readme_html)
        body += ("<div class='cm'><a class='btn' href='/edit/README.md'>✎ 在编辑器中改进它</a>"
                 "<span style='color:var(--muted);font-size:12px'>注意：编辑器提交到当前连接的仓库；要改 Profile README 请先在「仓库列表」连接 %s/%s</span></div>" % (esc(login), esc(login)))
    else:
        body += ("<div class='hintbox'>还没有个人主页 README。<b>做法</b>：新建一个与用户名同名的<b>公开仓库</b>（%s/%s），"
                 "在软件「仓库列表」页连接它，再用<a href='/edit/README.md'> README 编辑器</a>选「个人主页 Profile README」模板写好并提交，"
                 "主页就会像 GitHub 一样展示它。</div>" % (esc(login), esc(login)))
    # 创意组件画廊
    body += ("<div class='sect'>✨ 创意组件画廊 <span class='sub'>点「插入」把组件写进编辑器；外部服务（统计卡、徽章等）需要联网才会显示图片</span></div>")
    cards = []
    for i, (cat, name, md) in enumerate(SNIPPETS):
        filled = fill_placeholders(md, login)
        cards.append("<div class='gcard'><div class='ghead'><span class='cat'>%s</span><b>%s</b>"
                     "<a class='right' style='margin-left:auto' href='/edit/README.md?snippet=%d'>✎ 插入到编辑器</a></div>"
                     "<div class='gbody md'>%s</div></div>" % (esc(cat), esc(name), i, render_markdown(filled)))
    body += "<div class='gallery'>%s</div>" % "".join(cards)
    body += "</div></div></div></div>"
    return page_shell("个人主页 · " + login, body)


def dispatch(h, method):
    u = urllib.parse.urlsplit(h.path)
    route = u.path
    site = h.server.site  # type: ignore[attr-defined]
    if route == "/favicon.ico":
        return h._send(b"", 204, "image/x-icon")
    if route == "/api/render" and method == "POST":
        text = h.rfile.read(int(h.headers.get("Content-Length", "0"))).decode("utf-8")
        return h._send(render_markdown(text), 200)
    if route == "/api/commit" and method == "POST":
        req = json.loads(h.rfile.read(int(h.headers.get("Content-Length", "0"))).decode("utf-8"))
        client, repo = site.state()
        owner, name = site.owner_repo[1].split("/")
        tmp = Path(tempfile.mkdtemp(prefix="ghsync_")) / posixpath.basename(req["path"])
        tmp.write_text(req["content"], encoding="utf-8")
        c = client.upload(owner, name, repo["default_branch"], [(str(tmp), req["path"])], req["message"] or "Update " + req["path"])
        site.cache.clear()
        return h._send(json.dumps({"ok": True, "sha": c["sha"]}), 200, "application/json")
    if route.startswith("/raw/"):
        entry = site.find(route[5:])
        if not entry:
            return h._send(page_shell("未找到", "<div class='container'><div class='notice'>文件不存在</div></div>"), 404)
        ctype = "image/" + posixpath.splitext(entry["path"])[1].lstrip(".").lower() if posixpath.splitext(entry["path"])[1].lower() in IMG_EXT else "application/octet-stream"
        return h._send(site.read(entry), 200, ctype)
    if route.startswith("/blob/"):
        entry = site.find(route[6:])
        if not entry or entry["type"] != "blob":
            return h._send(page_shell("未找到", "<div class='container'><div class='notice'>文件不存在</div></div>"), 404)
        return h._send(page_blob(site, entry))
    if route.startswith("/tree/"):
        path = route[6:].strip("/")
        entry = site.find(path)
        if not entry or entry["type"] != "tree":
            return h._send(page_shell("未找到", "<div class='container'><div class='notice'>目录不存在</div></div>"), 404)
        return h._send(page_tree(site, path))
    if route.startswith("/edit/"):
        return h._send(page_edit(site, route[6:].strip("/") or "README.md"))
    if route == "/img":
        q = urllib.parse.parse_qs(u.query)
        url = (q.get("url") or [""])[0]
        try:
            blob, ctype = fetch_external_image(url)
        except Exception as e:  # noqa: BLE001
            return h._send(page_shell("代理失败", "<div class='container'><div class='notice'>经本机代理也无法获取该图片：%s<br>%s</div></div>" % (esc(url), esc(e))), 502)
        return h._send(blob, 200, ctype)
    if route.startswith("/ext/"):
        parts = route[5:].split("/", 3)
        if len(parts) < 4 or not all(parts[:3]):
            return h._send(page_shell("未找到", "<div class='container'><div class='notice'>代理地址格式：/ext/用户/仓库/分支/文件路径</div></div>"), 404)
        owner, name, branch, fpath = parts
        try:
            client, _repo = site.state()
            data = client.get("/repos/%s/%s/contents/%s" % (owner, name, fpath), ref=branch)
            import base64 as _b64
            blob = _b64.b64decode(data["content"])
        except Exception:  # noqa: BLE001
            return h._send(page_shell("未找到", "<div class='container'><div class='notice'>经 GitHub API 也找不到该文件（可能还没生成）：%s</div></div>" % esc(route)), 404)
        ext = posixpath.splitext(fpath)[1].lower().lstrip(".")
        ctype = {"svg": "image/svg+xml", "png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg",
                 "gif": "image/gif", "webp": "image/webp", "ico": "image/x-icon"}.get(ext, "application/octet-stream")
        return h._send(blob, 200, ctype)
    if route == "/profile":
        return h._send(page_profile(site))
    if route == "/":
        return h._send(page_tree(site))
    h._send(page_shell("未找到", "<div class='container'><div class='notice'>页面不存在，<a href='/'>返回仓库首页</a></div></div>"), 404)
