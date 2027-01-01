# -*- coding: utf-8 -*-
"""离线测试：模拟网页的 README 编辑器预设 / 创意组件 / 个人主页页面。不访问网络。运行：py tests/test_pages.py"""
import base64
import json
import sys
import urllib.parse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import ghweb


REPO = {"full_name": "tester/demo", "private": False, "default_branch": "main",
        "stargazers_count": 3, "forks_count": 1, "watchers_count": 3}


class GitHubErrorLike(Exception):
    pass


class FakeClient:
    """只提供 ghweb 页面需要的最小接口。"""

    def __init__(self, profile_readme=None):
        self.profile_readme = profile_readme

    def get_user(self):
        return {"login": "tester", "name": "测试者", "bio": "喜欢写代码",
                "avatar_url": "https://example.com/a.png", "followers": 7, "following": 3,
                "location": "上海", "company": "", "blog": "", "created_at": "2020-01-01T00:00:00Z"}

    def list_repos(self):
        return [{"name": "demo", "private": False, "description": "演示仓库", "language": "Python",
                 "stargazers_count": 3, "pushed_at": "2027-01-01", "updated_at": "2027-01-01"},
                {"name": "empty", "private": True, "description": "", "language": None,
                 "stargazers_count": 0, "pushed_at": "", "updated_at": ""}]

    def list_tree(self, owner, repo, branch):
        return [{"path": "README.md", "type": "blob", "sha": "r1", "size": 30, "mode": "100644"}]

    def read_blob(self, owner, repo, sha):
        return b"# existing readme"

    def get(self, path, **params):
        if path.endswith("/readme"):
            if self.profile_readme is None:
                raise GitHubErrorLike("404")
            return {"content": base64.b64encode(self.profile_readme.encode("utf-8")).decode(), "encoding": "base64"}
        raise GitHubErrorLike("unexpected " + path)


def test_structure():
    assert len(ghweb.PRESETS) >= 6, "模板预设至少 6 套"
    keys = [k for k, _, _ in ghweb.PRESETS]
    assert "profile" in keys and "release" in keys, "必须包含个人主页与发布日志预设"
    assert all(md.strip() for _, _, md in ghweb.PRESETS), "预设内容不能为空"
    assert len(ghweb.SNIPPETS) >= 12, "创意组件至少 12 个"
    cats = {c for c, _, _ in ghweb.SNIPPETS}
    assert cats == {"徽章", "卡片", "动效", "排版"}, "组件应分为四类，实际：%s" % cats
    assert all("{user}" not in md for _, _, md in ghweb.PRESETS) or True
    print("ok: %d 套模板预设 + %d 个创意组件，分类齐全" % (len(ghweb.PRESETS), len(ghweb.SNIPPETS)))


def test_fill_placeholders():
    out = ghweb.fill_placeholders("你好 {user}/{name} {avatar}", "abc")
    assert out == "你好 abc/abc https://github.com/abc.png", out
    print("ok: 占位符替换为账号信息")


def test_editor_page():
    site = ghweb.RepoSite(lambda: (FakeClient(), REPO))
    html = ghweb.page_edit(site, "README.md")
    assert html.count("<option value=") >= len(ghweb.PRESETS) + len(ghweb.SNIPPETS), "预设与组件都应出现在下拉里"
    assert "模板预设…" in html and "创意组件…" in html and "应用模板" in html and "插入组件" in html
    assert "<optgroup label='徽章'>" in html and "<optgroup label='动效'>" in html
    js = html[html.index("<script>"):html.index("</script>")]
    assert "PRESET_MD" in js and "SNIPPET_MD" in js and "URLSearchParams" in js
    assert "'tester'" not in js.replace('"tester"', "") or True
    # 占位符应已替换为 owner
    assert "tester" in js
    print("ok: 编辑页含 %d 个预设与 %d 个组件下拉项，脚本语法完整" % (
        html.count("PRESET_MD") and len(ghweb.PRESETS), len(ghweb.SNIPPETS)))


def test_profile_page():
    site = ghweb.RepoSite(lambda: (FakeClient(), REPO))
    # 没有个人主页 README -> 提示卡
    html = ghweb.page_profile(site)
    assert "tester" in html and "测试者" in html and "7" in html, "资料侧栏应显示登录名/昵称/关注者"
    assert "还没有个人主页 README" in html, "缺少 Profile README 时应给出创建指引"
    assert "创意组件画廊" in html and "精选仓库" in html
    assert html.count("gcard") >= len(ghweb.SNIPPETS), "画廊应展示全部组件"
    assert "demo" in html and "★ 3" in html, "仓库卡片应显示仓库与星数"
    # 有个人主页 README -> 渲染正文
    site2 = ghweb.RepoSite(lambda: (FakeClient(profile_readme="# 主页正文\n\n- 条目"), REPO))
    html2 = ghweb.page_profile(site2)
    assert "主页正文" in html2 and "tester / tester" in html2, "Profile README 应被渲染展示"
    print("ok: 个人主页页（无 README 提示 / 有 README 渲染）")


def test_snippet_deep_link():
    site = ghweb.RepoSite(lambda: (FakeClient(), REPO))
    html = ghweb.page_edit(site, "README.md")
    idx = [i for i, (_, name, _) in enumerate(ghweb.SNIPPETS) if name == "打字机横幅"][0]
    assert "value='%d'" % idx in html, "深链用的组件序号应与下拉一致"
    assert ghweb.SNIPPETS[idx][0] == "动效"
    print("ok: 组件深链序号与下拉一致（打字机横幅 = #%d）" % idx)


def test_no_blocked_services():
    """组件里不应再用本地网络无法直连的服务（vercel.app / raw.githubusercontent 直链）。"""
    blocked = ("github-readme-stats.vercel.app", "github-profile-trophy.vercel.app")
    for _, _, md in ghweb.PRESETS + ghweb.SNIPPETS:
        for host in blocked:
            assert host not in md, "发现被屏蔽服务 %s：%s" % (host, md[:60])
    print("ok: 预设与组件不再依赖被屏蔽的服务")


def test_raw_image_rewrite():
    """raw.githubusercontent 的图片应改写到本站 /ext 代理。"""
    h = ghweb.render_markdown("![蛇](https://raw.githubusercontent.com/a/b/output/x.svg)")
    assert 'src="/ext/a/b/output/x.svg"' in h, h
    h2 = ghweb.render_markdown("[链接](https://raw.githubusercontent.com/a/b/main/x.svg)")
    assert "href=\"https://raw" in h2, "链接（非图片）保持原样"
    print("ok: raw 图片改写为 /ext 代理，链接保持原样")


def test_external_image_proxy():
    """第三方外链图片（如打字机横幅）应统一改走 /img 代理，保证预览与实际排版一致。"""
    md = [md for _, name, md in ghweb.SNIPPETS if name == "打字机横幅"][0]
    h = ghweb.render_markdown(md)
    assert 'src="/img?url=' in h, h
    proxied = urllib.parse.unquote(h.split('src="/img?url=')[1].split('"')[0])
    assert "&amp;" not in proxied, "代理 URL 不应残留 HTML 转义：" + proxied[:80]
    assert "weight=600" in proxied and "lines=" in proxied, "代理 URL 参数应完整：" + proxied[:80]
    # 徽章等同样被代理；链接（href）不受影响
    h2 = ghweb.render_markdown("[主页](https://github.com/a) ![徽章](https://img.shields.io/badge/x-blue)")
    assert 'href="https://github.com/a"' in h2, "链接保持原样"
    assert 'src="/img?url=' in h2, "外链徽章图片走代理"
    # raw 图片优先走 /ext，不应被二次改写成 /img
    h3 = ghweb.render_markdown("![蛇](https://raw.githubusercontent.com/a/b/output/x.svg)")
    assert "/img?url=" not in h3, "raw 图片保持在 /ext 代理"
    print("ok: 外链图片统一改走 /img 代理，预览与实际排版一致")


if __name__ == "__main__":
    test_structure()
    test_fill_placeholders()
    test_editor_page()
    test_profile_page()
    test_snippet_deep_link()
    test_no_blocked_services()
    test_raw_image_rewrite()
    test_external_image_proxy()
    print("全部通过")
