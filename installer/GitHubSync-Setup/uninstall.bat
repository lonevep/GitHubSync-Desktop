@echo off
rem GitHub Sync - remove shortcuts and program files (saved token is kept)
taskkill /im GitHubSync.exe /f >nul 2>&1
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0remove_shortcuts.ps1"
set "T=%LOCALAPPDATA%\GitHubSync"
if exist "%T%\GitHubSync.exe" del /q "%T%\GitHubSync.exe"
if exist "%T%\icon.ico" del /q "%T%\icon.ico"
if exist "%T%\uninstall.bat" del /q "%T%\uninstall.bat"
if exist "%T%" rmdir "%T%"
echo GitHub Sync uninstalled.
pause
