GitHub Sync installer package
=============================
Folder: installer\GitHubSync-Setup\
  GitHubSync.exe       main program (single file, can run directly without installing)
  icon.ico             program icon
  install.bat          install: copies files to %LOCALAPPDATA%\GitHubSync and creates
                       Desktop + Start Menu shortcuts ("GitHub Sync")
  uninstall.bat        removes program files and shortcuts (saved token is kept)
  make_shortcuts.ps1 / remove_shortcuts.ps1   helper scripts used by the two bat files

Install:  double-click install.bat
Uninstall: double-click uninstall.bat (also copied into the install folder)
Rebuild:  py -m PyInstaller --onefile --windowed --name GitHubSync --icon assets/icon.ico --add-data "assets/icon.ico;assets" github_sync.py
