@echo off
rem GitHub Sync launcher - starts the desktop app with the Python that has tkinter.
cd /d "%~dp0"
py github_sync.py
if errorlevel 1 pause
