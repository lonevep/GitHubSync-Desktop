# -*- coding: utf-8 -*-
"""版本号与更新检查的离线测试（不访问网络）。运行：py tests/test_version.py"""
import sys
import tempfile
import types
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import github_sync as gs  # noqa: E402

REAL_GET = gs.requests.get
REAL_SETTINGS_FILE = gs.SETTINGS_FILE
REAL_NEW_SESSION = gs.new_session


class Resp:
    def __init__(self, status, data=None):
        self.status_code, self._data = status, data

    def json(self):
        if self._data is None:
            raise ValueError("no json")
        return self._data


def with_feed(responses, settings=None):
    """把网络请求和设置文件换成假的；responses 依次是每次请求得到的响应或异常。"""
    tmp = Path(tempfile.mkdtemp()) / "settings.json"
    if settings is not None:
        tmp.write_text(settings, encoding="utf-8")
    calls = []

    def fake_get(url, headers=None, timeout=None):
        calls.append(url)
        r = responses[min(len(calls) - 1, len(responses) - 1)]
        if isinstance(r, Exception):
            raise r
        return r

    fake_session = types.SimpleNamespace(get=fake_get)
    gs.requests.get = fake_get
    gs.new_session = lambda: fake_session  # 程序通过 new_session() 发起查询
    gs.SETTINGS_FILE = tmp
    return calls


def restore():
    gs.requests.get, gs.SETTINGS_FILE, gs.new_session = REAL_GET, REAL_SETTINGS_FILE, REAL_NEW_SESSION


def test_parse_and_compare():
    assert gs.parse_version("v1.2.3") == (1, 2, 3)
    assert gs.parse_version("1.2") == (1, 2, 0)
    assert gs.parse_version("v2.0.0-beta.1") == (2, 0, 0)
    assert gs.parse_version("nightly") is None and gs.parse_version(None) is None
    real = gs.APP_VERSION
    for latest, expected in (("9.9.9", "update"), ("v" + real, "latest"), ("v0.0.1", "ahead"), ("abc", "unknown")):
        gs.APP_VERSION = "1.1.0"
        assert gs.compare_versions(latest) == expected, (latest, gs.compare_versions(latest))
        gs.APP_VERSION = real
    print("ok: 版本号解析与比较")


def test_fetch_latest():
    calls = with_feed([Resp(200, {"tag_name": "v1.2.0", "html_url": "https://github.com/a/b/releases/tag/v1.2.0",
                                  "published_at": "2026-12-20T10:00:00Z", "name": "Release 1.2.0"})])
    info = gs.fetch_latest_version("a/b", token="tok")
    assert info == {"version": "1.2.0", "tag": "v1.2.0", "url": "https://github.com/a/b/releases/tag/v1.2.0",
                    "published": "2026-12-20", "name": "Release 1.2.0"}
    assert calls == ["https://api.github.com/repos/a/b/releases/latest"]

    with_feed([Resp(404, {"message": "Not Found"})])
    info = gs.fetch_latest_version("a/b")
    assert info["version"] is None and info["url"] == "https://github.com/a/b/releases"
    assert gs.describe_update(info)["state"] == "unreleased"

    for bad, text in ((Resp(403, {}), "限制"), (Resp(429, {}), "限制"), (Resp(500, {"message": "x"}), "HTTP 500"),
                      (Resp(200, None), "无法识别"), (gs.requests.ConnectionError("down"), "无法连接")):
        with_feed([bad])
        try:
            gs.fetch_latest_version("a/b")
            raise SystemExit("should fail: %s" % bad)
        except gs.GitHubError as exc:
            assert text in str(exc), (bad, exc)

    with_feed([Resp(200, {"tag_name": "nightly", "html_url": "u"})])
    assert gs.describe_update(gs.fetch_latest_version("a/b"))["state"] == "unknown"
    print("ok: 查询最新版本（正常 / 未发布 / 限流 / 服务器错误 / 断网 / 异常标签）")


def test_update_source_setting():
    calls = with_feed([Resp(200, {"tag_name": "v1.0.0"})], settings='{"update_repo": "someone/other"}')
    assert gs.update_repo_name() == "someone/other"
    gs.fetch_latest_version()
    assert calls == ["https://api.github.com/repos/someone/other/releases/latest"]
    tmp = gs.SETTINGS_FILE
    restore()
    for content, expected in (('{"update_repo": "bad format"}', gs.UPDATE_REPO), ("not json", gs.UPDATE_REPO),
                              ("[]", gs.UPDATE_REPO), ('{"update_repo": "x/y"}', "x/y")):
        with_feed([], settings=content)
        assert gs.update_repo_name() == expected, content
        restore()
    print("ok: 更新来源设置（自定义 / 非法内容回退默认）")


if __name__ == "__main__":
    try:
        test_parse_and_compare()
        test_fetch_latest()
        test_update_source_setting()
    finally:
        restore()
    print("ALL PASSED")
