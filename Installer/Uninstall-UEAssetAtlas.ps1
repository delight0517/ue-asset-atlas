<#
.SYNOPSIS
Cleanly uninstalls UE Asset Atlas, shortcuts, registry entry, and optionally DCC addons.
#>
[CmdletBinding()]
param(
    [string]$InstallDir = (Join-Path $env:LOCALAPPDATA 'UEAssetAtlas\App'),
    [switch]$RemoveAddons
)

$ErrorActionPreference = 'Continue'

# Stop running app if active
Get-Process 'ue_asset_atlas' -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue
Start-Sleep -Milliseconds 300

# Remove shortcuts
$desktopLnk = Join-Path ([Environment]::GetFolderPath('Desktop')) 'UE Asset Atlas.lnk'
$startLnk = Join-Path ([Environment]::GetFolderPath('Programs')) 'UE Asset Atlas.lnk'
foreach ($lnk in $desktopLnk, $startLnk) {
    if (Test-Path $lnk) { Remove-Item -Force $lnk -ErrorAction SilentlyContinue }
}

# Remove Windows Uninstall registry key
$RegPath = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\UEAssetAtlas'
if (Test-Path $RegPath) {
    Remove-Item -Path $RegPath -Recurse -Force -ErrorAction SilentlyContinue
}

if ($RemoveAddons) {
    $BlenderAppData = Join-Path $env:APPDATA 'Blender Foundation\Blender'
    if (Test-Path $BlenderAppData) {
        Get-ChildItem -Path $BlenderAppData -Directory | ForEach-Object {
            $ad = Join-Path $_.FullName 'scripts\addons'
            foreach ($f in 'substance_painter_export.py', 'uv_seam_autobake.py', 'texture_group_outline.py', 'plane_sweep_select.py', 'clean_stray_vertices.py', 'blend_drop_importer.py', 'auto_uv_texture_preview.py') {
                $p = Join-Path $ad $f
                if (Test-Path $p) { Remove-Item -Force $p -ErrorAction SilentlyContinue }
            }
        }
    }
    foreach ($spFolder in @('startup', 'plugins')) {
        $spPlugin = Join-Path $env:USERPROFILE "Documents\Adobe\Adobe Substance 3D Painter\python\$spFolder\blender_live_link.py"
        if (Test-Path $spPlugin) { Remove-Item -Force $spPlugin -ErrorAction SilentlyContinue }
    }
}

if (Test-Path $InstallDir) {
    Remove-Item -Path $InstallDir -Recurse -Force -ErrorAction SilentlyContinue
}

Write-Output "UE_ASSET_ATLAS_UNINSTALLED_OK"
