# -*- coding: utf-8 -*-
"""启动已安装的 GitHubSync.exe，截取窗口画面并检查是否正常启动。
运行：py tools/shot_exe.py [输出png]
"""
import ctypes
import subprocess
import sys
import time
from ctypes import wintypes
from pathlib import Path

from PIL import ImageGrab

exe = Path(sys.argv[1]) if len(sys.argv) > 1 else Path.home() / "AppData/Local/GitHubSync/GitHubSync.exe"
out = Path(sys.argv[2]) if len(sys.argv) > 2 else Path("assets/installed_exe.png")
proc = subprocess.Popen([str(exe)])
time.sleep(16)
user32 = ctypes.windll.user32
hwnd = 0


# 标题形如 "GitHub Sync v1.1.0 - GitHub 仓库同步"，按前缀匹配，版本号变化后仍能找到
@ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)
def _find(h, _):
    global hwnd
    title = ctypes.create_unicode_buffer(256)
    user32.GetWindowTextW(h, title, 256)
    if user32.IsWindowVisible(h) and title.value.startswith("GitHub Sync v") and "仓库同步" in title.value:
        hwnd = h
        return False
    return True


user32.EnumWindows(_find, 0)
print("pid", proc.pid, "hwnd", hwnd, "running", proc.poll() is None)
if hwnd:
    user32.SetForegroundWindow(hwnd)
    time.sleep(0.5)
    r = wintypes.RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(r))
    ImageGrab.grab(bbox=(r.left, r.top, r.right, r.bottom)).save(out)
    print("saved", out, r.right - r.left, "x", r.bottom - r.top)
subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], capture_output=True)  # 连同子进程一起结束
# --smoke 退出码检查
rc = subprocess.run([str(exe), "--smoke"]).returncode
print("smoke exit code:", rc)
