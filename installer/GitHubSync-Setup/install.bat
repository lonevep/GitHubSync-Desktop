@echo off
rem GitHub Sync - install to %LOCALAPPDATA%\GitHubSync and create shortcuts
setlocal
set "TARGET=%LOCALAPPDATA%\GitHubSync"
set "SRC=%~dp0"
if not exist "%TARGET%" mkdir "%TARGET%"
copy /y "%SRC%GitHubSync.exe" "%TARGET%\" >nul
copy /y "%SRC%icon.ico" "%TARGET%\" >nul
copy /y "%SRC%uninstall.bat" "%TARGET%\" >nul
powershell -NoProfile -ExecutionPolicy Bypass -File "%SRC%make_shortcuts.ps1"
echo.
echo GitHub Sync installed to: %TARGET%
echo Start it from the desktop shortcut "GitHub Sync".
pause
