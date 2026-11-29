<#
.SYNOPSIS
Installs the bundled Blender (Export/Import/Drag-Drop + Seam Auto-Bake) and
Adobe Substance 3D Painter (Live Link + Export to Blender) bridge plugins.
#>
[CmdletBinding()]
param(
    [switch]$SkipEnable
)

$ErrorActionPreference = 'Stop'
$RepoRoot = Split-Path -Parent $PSScriptRoot
$BlenderSrc = Join-Path $RepoRoot 'Integrations\Blender'
$PainterSrc = Join-Path $RepoRoot 'Integrations\SubstancePainter'

# 1. Install into all detected Blender 4.x / 5.x user addon directories (default 5.0)
$BlenderAppData = Join-Path $env:APPDATA 'Blender Foundation\Blender'
$Versions = @()
if (Test-Path $BlenderAppData) {
    $Versions = Get-ChildItem -Path $BlenderAppData -Directory | Select-Object -ExpandProperty Name
}
if (-not $Versions -or $Versions.Count -eq 0) {
    $Versions = @('5.0')
}

foreach ($ver in $Versions) {
    $addonDir = Join-Path $BlenderAppData "$ver\scripts\addons"
    New-Item -ItemType Directory -Force -Path $addonDir | Out-Null
    Copy-Item -Force (Join-Path $BlenderSrc 'substance_painter_export.py') (Join-Path $addonDir 'substance_painter_export.py')
    Copy-Item -Force (Join-Path $BlenderSrc 'uv_seam_autobake.py') (Join-Path $addonDir 'uv_seam_autobake.py')
    Copy-Item -Force (Join-Path $BlenderSrc 'texture_group_outline.py') (Join-Path $addonDir 'texture_group_outline.py')
    Write-Output "[Blender $ver] Installed substance_painter_export.py, uv_seam_autobake.py & texture_group_outline.py -> $addonDir"
}

# 2. Install Substance 3D Painter Live Link plugin
$PainterPluginDir = Join-Path $env:USERPROFILE 'Documents\Adobe\Adobe Substance 3D Painter\python\plugins'
New-Item -ItemType Directory -Force -Path $PainterPluginDir | Out-Null
Copy-Item -Force (Join-Path $PainterSrc 'blender_live_link.py') (Join-Path $PainterPluginDir 'blender_live_link.py')
Write-Output "[Substance Painter] Installed blender_live_link.py -> $PainterPluginDir"

# 3. Optionally enable addons in Blender 5.0 headless
if (-not $SkipEnable) {
    $BlenderExe = 'C:\Program Files\Blender Foundation\Blender 5.0\blender.exe'
    if (Test-Path $BlenderExe) {
        & $BlenderExe -b --python-expr "import bpy, addon_utils; addon_utils.enable('substance_painter_export', default_set=True, persistent=True); addon_utils.enable('uv_seam_autobake', default_set=True, persistent=True); addon_utils.enable('texture_group_outline', default_set=True, persistent=True); bpy.ops.wm.save_userpref(); print('BLENDER_ADDONS_ENABLED_OK')"
    }
}

Write-Output ""
Write-Output "Done! In Substance 3D Painter, enable Python > Plugins > blender_live_link once."
