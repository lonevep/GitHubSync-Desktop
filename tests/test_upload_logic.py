# -*- coding: utf-8 -*-
"""离线测试：用内存版 Git Data API 模拟，验证 upload() 的目录树构建 / 增量 / 空仓库 / 下载逻辑。
运行：py -m pytest tests/test_upload_logic.py  或  py tests/test_upload_logic.py
"""
import base64
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import github_sync as gs  # noqa: E402


class FakeGitHub(gs.GitHubClient):
    """内存模拟：blobs / trees(base_tree) / commits / refs。"""

    def __init__(self, seed=None):
        super().__init__("fake")
        self.blobs, self.trees, self.commits, self.refs, self.calls = {}, {}, {}, {}, []
        if seed:  # seed: {path: bytes} 预置一个已有提交
            self._seed(seed)

    def _seed(self, files):
        root = {}
        for p, data in files.items():
            d = root
            parts = p.split("/")
            for part in parts[:-1]:
                d = d.setdefault(part, {})
            d[parts[-1]] = data

        def build(d):
            entries = {}
            for name, v in d.items():
                entries[name] = ("b", self._blob(v)) if isinstance(v, bytes) else ("t", build(v))
            return self._tree_sha(None, entries)

        csha = "c" + "0" * 39
        self.commits[csha] = {"tree": build(root), "parents": []}
        self.refs["main"] = csha

    def _blob(self, data):
        sha = gs_requests_sha(data)
        self.blobs[sha] = data
        return sha

    def _tree_sha(self, base, entries):
        merged = dict(self.trees.get(base, {}))
        merged.update({k: v for k, v in entries.items() if v is not None})
        sha = "t%04d" % len(self.trees)
        self.trees[sha] = merged
        return sha

    def request(self, method, path, timeout=120, **kw):
        self.calls.append((method, path))
        parts = path.strip("/").split("/")
        kind = parts[-1] if method != "POST" else parts[-1]
        body = kw.get("json", {})
        if method == "POST" and path.endswith("/git/blobs"):
            return Ok({"sha": self._blob(base64.b64decode(body["content"]))})
        if method == "POST" and path.endswith("/git/trees"):
            entries = {e["path"]: (e["type"][0], e["sha"]) for e in body["tree"]}
            return Ok({"sha": self._tree_sha(body.get("base_tree"), entries)})
        if method == "POST" and path.endswith("/git/commits"):
            sha = "c%03d" % (len(self.commits) + 1)
            self.commits[sha] = {"tree": body["tree"], "parents": [p for p in body["parents"] if p in self.commits]}
            return Ok(dict(self.commits[sha], sha=sha))
        if method == "POST" and path.endswith("/git/refs"):
            self.refs[body["ref"].split("/")[-1]] = body["sha"]
            return Ok({})
        if method == "PATCH":
            self.refs[parts[-1]] = body["sha"]
            return Ok({})
        if path.endswith("/git/ref/heads/" + parts[-1]):
            if parts[-1] not in self.refs:
                raise gs.GitHubError("GitHub API 返回 409：Git Repository is empty.")
            return Ok({"object": {"sha": self.refs[parts[-1]]}})
        if "/git/commits/" in path:
            c = self.commits[parts[-1]]
            return Ok({"sha": parts[-1], "tree": {"sha": c["tree"]}, "parents": [{"sha": p} for p in c["parents"]]})
        if "/git/trees/" in path:
            sha = parts[-1]
            out = []
            for name, (typ, esha) in self.trees.get(sha, {}).items():
                out.append({"path": name, "type": "blob" if typ == "b" else "tree", "sha": esha, "size": len(self.blobs.get(esha, b""))})
            return Ok({"tree": out})
        if "/git/blobs/" in path:
            return Ok({"content": base64.b64encode(self.blobs[parts[-1]]).decode()})
        raise AssertionError("unexpected " + method + " " + path)

    def get(self, path, **params):
        if "/git/trees/" in path:   # 递归展开
            sha = path.split("/")[-1]
            if sha not in self.trees:           # 真实 API 允许传分支名，这里换算成 tree sha
                sha = self.commits[self.refs[sha]]["tree"]
            out = []
            def walk(sha, prefix):
                for name, (typ, esha) in self.trees[sha].items():
                    p = prefix + name
                    if typ == "b":
                        out.append({"path": p, "type": "blob", "sha": esha, "size": len(self.blobs[esha])})
                    else:
                        out.append({"path": p, "type": "tree", "sha": esha})
                        walk(esha, p + "/")
            walk(sha, "")
            return {"tree": out}
        return self.request("GET", path, params=params).json()

    def files(self):
        """当前分支全部文件 {path: bytes}"""
        out = {}
        def walk(sha, prefix):
            for name, (typ, esha) in self.trees[sha].items():
                if typ == "b":
                    out[prefix + name] = self.blobs[esha]
                else:
                    walk(esha, prefix + name + "/")
        walk(self.commits[self.refs["main"]]["tree"], "")
        return out


class Ok(dict):
    def json(self):
        return self


def gs_requests_sha(data):
    import hashlib
    return hashlib.sha1(data).hexdigest()


def test_upload_nested_into_existing():
    gh = FakeGitHub(seed={"README.md": b"readme", "docs/old.txt": b"old", "测试/keep.txt": b"keep"})
    base = Path(__file__).parent / "fixtures"
    (base / "sub" / "deep").mkdir(parents=True, exist_ok=True)
    (base / "hello.txt").write_text("hello", encoding="utf-8")
    (base / "sub" / "deep" / "data.bin").write_bytes(bytes(range(10)))
    items = [(str(p), "测试/" + p.relative_to(base).as_posix()) for p in sorted(base.rglob("*")) if p.is_file()]
    c = gh.upload("me", "r", "main", items, "msg", lambda s: None)

    files = gh.files()
    assert set(files) == {"README.md", "docs/old.txt", "测试/keep.txt", "测试/hello.txt", "测试/sub/deep/data.bin"}
    assert files["测试/sub/deep/data.bin"] == bytes(range(10))
    assert gh.commits[c["sha"]]["parents"] == ["c" + "0" * 39]
    assert gh.refs["main"] == c["sha"]
    print("ok: 嵌套目录上传到已有仓库，保留原有文件")


def test_upload_to_empty_repo_creates_ref():
    gh = FakeGitHub()
    base = Path(__file__).parent / "fixtures"
    items = [(str(p), p.relative_to(base).as_posix()) for p in sorted(base.rglob("*")) if p.is_file()]
    c = gh.upload("me", "r", "main", items, "init", lambda s: None)
    assert gh.commits[c["sha"]]["parents"] == []
    assert set(gh.files()) == {"hello.txt", "sub/deep/data.bin"}
    assert any(m == "POST" and p.endswith("/git/refs") for m, p in gh.calls)
    print("ok: 空仓库首次上传通过 POST 创建分支引用")


def test_overwrite_keeps_siblings():
    gh = FakeGitHub(seed={"a/x.txt": b"1", "a/y.txt": b"2"})
    (Path(__file__).parent / "fixtures" / "hello.txt").write_text("new", encoding="utf-8")
    gh.upload("me", "r", "main", [(str(Path(__file__).parent / "fixtures" / "hello.txt"), "a/x.txt")], "u", lambda s: None)
    assert gh.files() == {"a/x.txt": b"new", "a/y.txt": b"2"}
    print("ok: 覆盖单个文件不影响同目录其他文件")


def test_download_folder():
    gh = FakeGitHub(seed={"a/b/x.txt": b"xx", "a/y.txt": b"y", "z.txt": b"z"})
    entry = [e for e in gh.list_tree("me", "r", "main") if e["path"] == "a"][0]
    import tempfile
    dest = Path(tempfile.mkdtemp())
    n = gh.download("me", "r", entry, dest, lambda s: None)
    assert n == 2 and (dest / "a" / "b" / "x.txt").read_bytes() == b"xx" and (dest / "a" / "y.txt").read_bytes() == b"y"
    print("ok: 文件夹递归下载")

def test_modify_delete_rename_move():
    gh = FakeGitHub(seed={"a/x.txt": b"1", "a/y.txt": b"2", "a/sub/z.txt": b"3", "b/k.txt": b"4", "same.txt": b"1"})
    c1 = gh.modify("me", "r", "main", deletes=["a/y.txt"], renames=[("a/x.txt", "a/renamed.txt")], message="m1")
    assert gh.files() == {"a/renamed.txt": b"1", "a/sub/z.txt": b"3", "b/k.txt": b"4", "same.txt": b"1"}
    assert gh.commits[c1["sha"]]["parents"] == ["c" + "0" * 39]
    c2 = gh.modify("me", "r", "main", deletes=["a"], message="m2")          # 删除整个文件夹
    assert gh.files() == {"b/k.txt": b"4", "same.txt": b"1"}
    gh.modify("me", "r", "main", renames=[("b", "c/d/e")], message="m3")     # 移动并重命名文件夹到不存在的多级目录
    assert gh.files() == {"c/d/e/k.txt": b"4", "same.txt": b"1"}
    try:
        gh.modify("me", "r", "main", deletes=["nope.txt"])
        raise SystemExit("should fail")
    except gs.GitHubError:
        pass
    print("ok: 删除文件 / 删除文件夹 / 重命名 / 跨目录移动")


if __name__ == "__main__":
    test_upload_nested_into_existing()
    test_upload_to_empty_repo_creates_ref()
    test_overwrite_keeps_siblings()
    test_download_folder()
    test_modify_delete_rename_move()
    print("ALL PASSED")
