# -*- coding: utf-8 -*-
"""用真实仓库（只读）启动模拟网页，并用 Edge 无头模式截图。运行：py tools/shot_site.py"""
import subprocess, sys, time, urllib.request
from pathlib import Path
import sys; sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import github_sync as g, ghweb

c = g.GitHubClient(g.token_from_gh())
repo = c.get_repo(*g.UPDATE_REPO.split("/"))
site = ghweb.RepoSite(lambda: (c, repo)); base = site.start()
for p in ("/", "/blob/README.md", "/edit/README.md"):
    r = urllib.request.urlopen(base + p, timeout=60); print(p, r.status, len(r.read()))
edge = r"C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe"
out = Path("assets"); out.mkdir(exist_ok=True)
for name, p, h in (("site_home", "/", 1400), ("site_blob", "/blob/README.md", 1000), ("site_edit", "/edit/README.md", 1000)):
    subprocess.run([edge, "--headless=new", "--disable-gpu", "--hide-scrollbars", "--virtual-time-budget=4000",
                    "--window-size=1280,%d" % h, "--screenshot=" + str((out / (name + ".png")).resolve()), base + p],
                   capture_output=True, timeout=60)
    print("shot", name, (out / (name + ".png")).exists())
