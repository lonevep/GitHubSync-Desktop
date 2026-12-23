# -*- coding: utf-8 -*-
"""模拟「旧版本看到新版本」：用本机假发布服务器返回 v9.9.9，把程序当作 v1.0.0 打开设置页并截图。
运行：py tools/sim_update_check.py"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import github_sync as gs


class Resp:
    status_code = 200

    def json(self):
        return {"tag_name": "v9.9.9", "name": "GitHub Sync v9.9.9",
                "html_url": "https://github.com/example/releases/tag/v9.9.9",
                "published_at": "2026-12-21T08:00:00Z"}


gs.requests.get = lambda *a, **k: Resp()  # 只替换「查询最新版本」这一条请求，其余请求照常访问 GitHub
gs.APP_VERSION = "1.0.0"
print("模拟旧版本 v%s，更新服务器返回 v9.9.9" % gs.APP_VERSION)
sys.argv = ["github_sync.py", "--page", "settings", "--screenshot", "assets/ui_settings_old_version.png"]
gs.main()
