$ErrorActionPreference = 'Stop'
$source = Join-Path $PSScriptRoot 'diamond_face_transform'
$addonRoot = Join-Path $env:APPDATA 'Blender Foundation\Blender\5.0\scripts\addons'
$target = Join-Path $addonRoot 'diamond_face_transform'
if (-not (Test-Path -LiteralPath (Join-Path $source '__init__.py'))) { throw "Add-on source not found: $source" }
New-Item -ItemType Directory -Path $addonRoot -Force | Out-Null
if (Test-Path -LiteralPath $target) {
    $backup = "$target.backup-$(Get-Date -Format 'yyyyMMdd-HHmmss')"
    Move-Item -LiteralPath $target -Destination $backup
    Write-Output "Previous installation backed up to: $backup"
}
Copy-Item -LiteralPath $source -Destination $target -Recurse
Write-Output "Installed Diamond Warp add-on to: $target"
Write-Output "Enable 'UE Asset Atlas Diamond Warp' in Blender Preferences and restart Blender."
