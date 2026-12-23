# Create Desktop and Start Menu shortcuts for GitHub Sync
$target = Join-Path $env:LOCALAPPDATA 'GitHubSync\GitHubSync.exe'
$ws = New-Object -ComObject WScript.Shell
$paths = @(
    (Join-Path ([Environment]::GetFolderPath('Desktop')) 'GitHub Sync.lnk'),
    (Join-Path ([Environment]::GetFolderPath('Programs')) 'GitHub Sync.lnk')
)
foreach ($p in $paths) {
    $l = $ws.CreateShortcut($p)
    $l.TargetPath = $target
    $l.IconLocation = "$target,0"
    $l.WorkingDirectory = Split-Path $target
    $l.Save()
    Write-Output "shortcut: $p"
}
