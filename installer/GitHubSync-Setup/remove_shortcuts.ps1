# Remove GitHub Sync shortcuts
$paths = @(
    (Join-Path ([Environment]::GetFolderPath('Desktop')) 'GitHub Sync.lnk'),
    (Join-Path ([Environment]::GetFolderPath('Programs')) 'GitHub Sync.lnk')
)
foreach ($p in $paths) {
    if (Test-Path $p) { Remove-Item $p; Write-Output "removed: $p" }
}
