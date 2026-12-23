# -*- coding: utf-8 -*-
"""
模拟 GitHub 网页：在本机启动一个仅限本机访问的小网站，用接近 github.com 的页面样式
展示当前连接的仓库（文件列表、文件夹、文件、README 渲染），并提供 README 在线编辑 / 预览。
只使用 Python 标准库 + markdown + pygments。
"""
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
def page_shell(title, body, site_base="/"):
    return ("<!doctype html><html lang='zh-CN'><head><meta charset='utf-8'><title>%s · GitHub Sync 模拟</title>"
            "<style>%s</style></head><body>%s</body></html>" % (esc(title), CSS, body))


def page_error(exc):
    return page_shell("出错了", "<div class='container'><div class='notice'>无法显示：%s<br>请回到 GitHub Sync 程序确认已连接仓库，然后刷新本页。</div>"
                       "<p><a href='/'>返回仓库首页</a></p></div>" % esc(exc))


def topbar(title):
    return ("<header class='topbar'><div class='container'><span class='logo'>◉ GitHub Sync</span>"
            "<span class='search'>模拟 GitHub 网页 · 仅在本机显示，数据来自真实的 %s</span>"
            "<a href='/'>仓库首页</a><a href='/edit/README.md'>新建 / 编辑 README</a></div></header>" % esc(title))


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
    return body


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
    body = topbar(repo["full_name"]) + repo_header(site, repo)
    body += ("<div class='container'><div class='cm'><a href='/'>%s</a> / <b>%s</b> %s</div>" % (esc(repo["full_name"]), esc(path),
             "<span class='label'>编辑</span>" if existing else "<span class='label'>新建</span>"))
    body += ("<form class='editor' id='f' onsubmit='return false'>"
             "<div class='bar'>路径 <input type='text' id='path' value='%s'> 分支 <b>%s</b>"
             "<span class='status' id='status'></span></div>"
             "<textarea id='text' spellcheck='false'></textarea><div class='pane md' id='preview'></div>"
             "<div class='bar'><button type='button' class='tool' data-ins='## '>标题</button><button type='button' class='tool' data-ins='**粗体**'>粗体</button>"
             "<button type='button' class='tool' data-ins='`代码`'>行内代码</button><button type='button' class='tool' data-ins='```\n代码\n```'>代码块</button>"
             "<button type='button' class='tool' data-ins='- 列表项'>列表</button><button type='button' class='tool' data-ins='[链接文字](https://)'>链接</button>"
             "<button type='button' class='tool' data-ins='![图片说明](图片路径)'>图片</button><button type='button' class='tool' data-ins='> 引用'>引用</button>"
             "<button type='button' class='tool' data-ins='| 列1 | 列2 |\n| --- | --- |\n| 内容 | 内容 |'>表格</button>"
             "<span class='status'>右侧实时预览 · 左侧编辑</span>"
             "<button type='button' class='tool' onclick='saveLocal()'>⇩ 保存到本地 README.md</button>"
             "<button type='button' class='tool' onclick='commit()'>↑ 提交到 %s</button></div></form>" % (esc(path), esc(branch), esc(branch)))
    body += ("<script>const INITIAL=%s;"
             "const t=document.getElementById('text'),p=document.getElementById('preview'),st=document.getElementById('status');"
             "t.value=INITIAL;let timer;"
             "function render(){st.textContent='正在渲染…';fetch('/api/render',{method:'POST',body:t.value})"
             ".then(r=>r.text()).then(h=>{p.innerHTML=h;st.textContent=''});}"
             "t.addEventListener('input',()=>{clearTimeout(timer);timer=setTimeout(render,250)});"
             "document.querySelectorAll('.tool[data-ins]').forEach(b=>b.onclick=()=>{const s=t.selectionStart,e=t.selectionEnd;"
             "t.setRangeText(b.dataset.ins,s,e,'end');t.focus();render();});"
             "function saveLocal(){const a=document.createElement('a');a.href=URL.createObjectURL(new Blob([t.value],{type:'text/markdown'}));"
             "a.download=document.getElementById('path').value.split('/').pop()||'README.md';a.click();st.textContent='已保存到本地下载';}"
             "function commit(){const msg=prompt('提交信息：','Update '+document.getElementById('path').value);if(msg===null)return;"
             "st.textContent='正在提交…';fetch('/api/commit',{method:'POST',headers:{'Content-Type':'application/json'},"
             "body:JSON.stringify({path:document.getElementById('path').value,content:t.value,message:msg})})"
             ".then(r=>r.json()).then(j=>{if(j.ok){st.textContent='提交成功 '+j.sha;setTimeout(()=>location='/',900)}else{st.textContent='失败：'+j.error}});}"
             "render();</script>" % json.dumps(initial).replace("</", "<\\/"))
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
    if route == "/":
        return h._send(page_tree(site))
    h._send(page_shell("未找到", "<div class='container'><div class='notice'>页面不存在，<a href='/'>返回仓库首页</a></div></div>"), 404)
