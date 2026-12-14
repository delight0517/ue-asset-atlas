<#
.SYNOPSIS
Installs and enables all (or selected) Blender and Substance 3D Painter bridge plugins.
#>
[CmdletBinding()]
param(
    [string]$Plugins = "",
    [switch]$SkipEnable
)

$ErrorActionPreference = 'Continue'
$RepoRoot = Split-Path -Parent $PSScriptRoot
$BlenderSrc = Join-Path $RepoRoot 'Integrations\Blender'
$ToolsBlender = Join-Path $RepoRoot 'Tools\Blender'
$PainterSrc = Join-Path $RepoRoot 'Integrations\SubstancePainter'

$AllIds = @(
    'substance_painter_export',
    'atlas_mixamo_bridge',
    'uv_seam_autobake',
    'texture_group_outline',
    'diamond_face_transform',
    'plane_sweep_select',
    'clean_stray_vertices',
    'continuous_mesh_stitch',
    'blend_drop_importer',
    'auto_uv_texture_preview',
    'select_holes_4key',
    'substance_painter_mode',
    'z0_floor_scale',
    'solid_ghost_zone',
    'collection_instance_offset',
    'blender_game_mcp_bridge',
    'principled_baker',
    'ucupaint'
)

$Selected = if ([string]::IsNullOrWhiteSpace($Plugins) -or $Plugins -eq 'all') {
    $AllIds
} else {
    $Plugins.Split(',') | ForEach-Object { $_.Trim() } | Where-Object { $_ -in $AllIds }
}

if (-not $Selected -or $Selected.Count -eq 0) {
    Write-Output "No valid plugins selected."
    exit 0
}

$BlenderAppData = Join-Path $env:APPDATA 'Blender Foundation\Blender'
$VersionSet = [System.Collections.Generic.HashSet[string]]::new([System.StringComparer]::OrdinalIgnoreCase)
if (Test-Path $BlenderAppData) {
    foreach ($d in @(Get-ChildItem -Path $BlenderAppData -Directory -ErrorAction SilentlyContinue)) {
        if ($d.Name -match '^\d+\.\d+$') { [void]$VersionSet.Add($d.Name) }
    }
}
$BlenderProgramFiles = Join-Path $env:ProgramFiles 'Blender Foundation'
if (Test-Path $BlenderProgramFiles) {
    foreach ($d in @(Get-ChildItem -Path $BlenderProgramFiles -Directory -ErrorAction SilentlyContinue)) {
        if ($d.Name -match '^Blender\s+(\d+\.\d+)') { [void]$VersionSet.Add($Matches[1]) }
    }
}
if ($VersionSet.Count -eq 0) {
    [void]$VersionSet.Add('5.3')
}
$Versions = @($VersionSet | Sort-Object { [version]$_ } -Descending)

$SingleFilePlugins = @(
    'substance_painter_export',
    'atlas_mixamo_bridge',
    'uv_seam_autobake',
    'texture_group_outline',
    'plane_sweep_select',
    'clean_stray_vertices',
    'continuous_mesh_stitch',
    'blend_drop_importer',
    'auto_uv_texture_preview',
    'select_holes_4key',
    'substance_painter_mode',
    'z0_floor_scale',
    'solid_ghost_zone',
    'collection_instance_offset',
    'blender_game_mcp_bridge'
)

$InstalledNames = @()
foreach ($ver in $Versions) {
    $addonDir = Join-Path $BlenderAppData "$ver\scripts\addons"
    try {
        New-Item -ItemType Directory -Force -Path $addonDir | Out-Null
    } catch {
        Write-Warning "Failed to create Blender addon dir ${addonDir}: $_"
        continue
    }

    foreach ($id in $Selected) {
        if ($id -in $SingleFilePlugins) {
            $src = Join-Path $BlenderSrc "$id.py"
            if (Test-Path $src) {
                Copy-Item -Force $src (Join-Path $addonDir "$id.py") -ErrorAction SilentlyContinue
                $InstalledNames += $id
            }
        } elseif ($id -eq 'diamond_face_transform') {
            $srcDir = Join-Path $ToolsBlender 'diamond_face_transform'
            $dstDir = Join-Path $addonDir 'diamond_face_transform'
            if (Test-Path $srcDir) {
                New-Item -ItemType Directory -Force -Path $dstDir | Out-Null
                Copy-Item -Recurse -Force "$srcDir\*" $dstDir -ErrorAction SilentlyContinue
                $InstalledNames += $id
            }
        } elseif ($id -eq 'ucupaint') {
            $ucpDir = Join-Path $addonDir 'ucupaint'
            if (-not (Test-Path $ucpDir)) {
                try {
                    $gitCmd = Get-Command git -ErrorAction SilentlyContinue
                    if ($gitCmd) {
                        & $gitCmd.Source clone --depth 1 https://github.com/ucupumar/ucupaint.git $ucpDir 2>$null | Out-Null
                    } else {
                        $tmpZip = Join-Path $env:TEMP ("ucupaint_" + [Guid]::NewGuid().ToString("N") + ".zip")
                        $tmpExtract = Join-Path $env:TEMP ("ucupaint_ext_" + [Guid]::NewGuid().ToString("N"))
                        Invoke-WebRequest -Uri 'https://github.com/ucupumar/ucupaint/archive/refs/heads/master.zip' -OutFile $tmpZip -UseBasicParsing -TimeoutSec 30
                        Expand-Archive -Path $tmpZip -DestinationPath $tmpExtract -Force
                        $inner = Get-ChildItem -Path $tmpExtract -Directory | Select-Object -First 1
                        if ($inner) {
                            Move-Item -Path $inner.FullName -Destination $ucpDir -Force
                        }
                        Remove-Item -Force -Recurse $tmpZip, $tmpExtract -ErrorAction SilentlyContinue
                    }
                } catch {
                    Write-Warning "Optional ucupaint install skipped: $_"
                }
            }
            if (Test-Path $ucpDir) { $InstalledNames += 'ucupaint' }
        } elseif ($id -eq 'principled_baker') {
            $pbDir = Join-Path $addonDir 'Principled-Baker'
            if (-not (Test-Path $pbDir)) {
                try {
                    $gitCmd = Get-Command git -ErrorAction SilentlyContinue
                    if ($gitCmd) {
                        & $gitCmd.Source clone --depth 1 https://github.com/danielenger/Principled-Baker.git $pbDir 2>$null | Out-Null
                    } else {
                        $tmpZip = Join-Path $env:TEMP ("pbaker_" + [Guid]::NewGuid().ToString("N") + ".zip")
                        $tmpExtract = Join-Path $env:TEMP ("pbaker_ext_" + [Guid]::NewGuid().ToString("N"))
                        Invoke-WebRequest -Uri 'https://github.com/danielenger/Principled-Baker/archive/refs/heads/master.zip' -OutFile $tmpZip -UseBasicParsing -TimeoutSec 30
                        Expand-Archive -Path $tmpZip -DestinationPath $tmpExtract -Force
                        $inner = Get-ChildItem -Path $tmpExtract -Directory | Select-Object -First 1
                        if ($inner) { Move-Item -Path $inner.FullName -Destination $pbDir -Force }
                        Remove-Item -Force -Recurse $tmpZip, $tmpExtract -ErrorAction SilentlyContinue
                    }
                } catch {
                    Write-Warning "Optional Principled-Baker install skipped: $_"
                }
            }
            if (Test-Path $pbDir) { $InstalledNames += 'Principled-Baker' }
        }
    }

    # For Blender >= 5.2 (5.2, 5.3+), also copy/sync open-source Open Painter extension + fork overlay
    try {
        if ([version]$ver -ge [version]'5.2') {
            $opExtDir = Join-Path $BlenderAppData "$ver\extensions\user_default\open_painter"
            if (-not (Test-Path $opExtDir)) {
                $existingOp = Get-ChildItem -Path $BlenderAppData -Directory -ErrorAction SilentlyContinue |
                    Sort-Object Name -Descending |
                    ForEach-Object { Join-Path $_.FullName 'extensions\user_default\open_painter' } |
                    Where-Object { Test-Path $_ } |
                    Select-Object -First 1
                if ($existingOp) {
                    New-Item -ItemType Directory -Force -Path (Split-Path -Parent $opExtDir) | Out-Null
                    Copy-Item -Path $existingOp -Destination $opExtDir -Recurse -Force -ErrorAction SilentlyContinue
                }
            }
            $opForkSrc = Join-Path $RepoRoot 'work\open-painter-fork'
            if ((Test-Path $opExtDir) -and (Test-Path $opForkSrc)) {
                Copy-Item -Path (Join-Path $opForkSrc '*') -Destination $opExtDir -Recurse -Force -ErrorAction SilentlyContinue
            }
        }
    } catch {}

    # Install startup auto-bootstrap + live hot-reload watcher so Blender updates apply without closing Blender
    try {
        $startupDir = Join-Path $BlenderAppData "$ver\scripts\startup"
        New-Item -ItemType Directory -Force -Path $startupDir | Out-Null
        $bootstrapPy = @'
import addon_utils, bpy, importlib, os, sys

_WATCH_STATE = {"mtime": None}

def _sp_mode_path():
    try:
        user_scripts = bpy.utils.user_resource('SCRIPTS', path="addons")
        if user_scripts:
            p = os.path.join(user_scripts, "substance_painter_mode.py")
            if os.path.isfile(p):
                return p
    except Exception:
        pass
    return None

def _ue_atlas_bootstrap():
    for mod in ("substance_painter_mode", "z0_floor_scale", "solid_ghost_zone", "collection_instance_offset", "blender_game_mcp_bridge", "atlas_mixamo_bridge", "bl_ext.user_default.open_painter"):
        try:
            _, loaded = addon_utils.check(mod)
            if not loaded:
                addon_utils.enable(mod, default_set=True, persistent=True)
        except Exception:
            pass
    p = _sp_mode_path()
    if p:
        try:
            _WATCH_STATE["mtime"] = os.path.getmtime(p)
        except Exception:
            pass
    if not bpy.app.timers.is_registered(_ue_atlas_watch_hot_reload):
        bpy.app.timers.register(_ue_atlas_watch_hot_reload, first_interval=3.0, persistent=True)
    return None

def _ue_atlas_watch_hot_reload():
    p = _sp_mode_path()
    if p:
        try:
            mt = os.path.getmtime(p)
            prev = _WATCH_STATE.get("mtime")
            if prev is not None and mt > prev + 0.05:
                _WATCH_STATE["mtime"] = mt
                mod = sys.modules.get("substance_painter_mode")
                if mod is not None:
                    try:
                        addon_utils.disable("substance_painter_mode", default_set=False)
                    except Exception:
                        pass
                    importlib.reload(mod)
                    addon_utils.enable("substance_painter_mode", default_set=True, persistent=True)
                    wm = getattr(bpy.context, "window_manager", None)
                    if wm:
                        for win in wm.windows:
                            if win.screen:
                                for area in win.screen.areas:
                                    area.tag_redraw()
        except Exception:
            pass
    return 3.0

def register():
    bpy.app.timers.register(_ue_atlas_bootstrap, first_interval=0.2)

def unregister():
    if bpy.app.timers.is_registered(_ue_atlas_watch_hot_reload):
        bpy.app.timers.unregister(_ue_atlas_watch_hot_reload)
'@
        Set-Content -Path (Join-Path $startupDir 'ue_atlas_auto_bootstrap.py') -Value $bootstrapPy -Encoding UTF8 -Force
    } catch {}
}

# Also install Substance Painter Live Link if substance_painter_export is selected
if ('substance_painter_export' -in $Selected) {
    try {
        $docsDir = [Environment]::GetFolderPath('MyDocuments')
        if ([string]::IsNullOrWhiteSpace($docsDir)) {
            $docsDir = Join-Path $env:USERPROFILE 'Documents'
        }
        $spDir = Join-Path $docsDir 'Adobe\Adobe Substance 3D Painter\python\plugins'
        New-Item -ItemType Directory -Force -Path $spDir | Out-Null
        $spSrc = Join-Path $PainterSrc 'blender_live_link.py'
        if (Test-Path $spSrc) {
            Copy-Item -Force $spSrc (Join-Path $spDir 'blender_live_link.py')
        }
    } catch {
        Write-Warning "Substance Painter Live Link copy skipped: $_"
    }
}

# Painter side of the Mixamo sender; python\modules holds the Blender script it runs headless.
if ('atlas_mixamo_bridge' -in $Selected) {
    try {
        $spPython = Join-Path ([Environment]::GetFolderPath('MyDocuments')) 'Adobe\Adobe Substance 3D Painter\python'
        New-Item -ItemType Directory -Force -Path (Join-Path $spPython 'startup'), (Join-Path $spPython 'modules') | Out-Null
        Copy-Item -Force (Join-Path $PainterSrc 'atlas_mixamo_send.py') (Join-Path $spPython 'startup\atlas_mixamo_send.py')
        Copy-Item -Force (Join-Path $BlenderSrc 'atlas_mixamo_bridge.py') (Join-Path $spPython 'modules\atlas_mixamo_bridge.py')
    } catch {
        Write-Warning "Substance Painter Mixamo sender copy skipped: $_"
    }
}

$UniqueIds = @($InstalledNames | Select-Object -Unique)
$RunningBlender = @(Get-Process -Name 'blender' -ErrorAction SilentlyContinue)
if (-not $SkipEnable -and $UniqueIds.Count -gt 0) {
    if ($RunningBlender.Count -gt 0) {
        Write-Output "BLENDER_RUNNING_LIVE_HOT_RELOAD: Kept $($RunningBlender.Count) running Blender instance(s) open; files updated safely for live hot-reload."
    } else {
        $BlenderExes = @(Get-ChildItem 'C:\Program Files\Blender Foundation\Blender *\blender.exe' -ErrorAction SilentlyContinue | Sort-Object FullName -Descending | Select-Object -ExpandProperty FullName)
        if (-not $BlenderExes -or $BlenderExes.Count -eq 0) {
            $cmd = Get-Command blender -ErrorAction SilentlyContinue
            if ($cmd) { $BlenderExes = @($cmd.Source) }
        }
        $pyList = ($UniqueIds | ForEach-Object { "'$_'" }) -join ','
        foreach ($BlenderExe in $BlenderExes) {
            if ($BlenderExe -and (Test-Path $BlenderExe)) {
                try {
                    & $BlenderExe -b --python-expr "import bpy, addon_utils; [addon_utils.enable(n, default_set=True, persistent=True) for n in [$pyList, 'bl_ext.user_default.open_painter'] if True]; bpy.ops.wm.save_userpref(); print('ENABLED_SELECTED:', [$pyList])" 2>&1 | Out-Null
                } catch {
                    Write-Warning "Blender headless addon enable skipped for ${BlenderExe}: $_"
                }
            }
        }
    }
}

Write-Output "INSTALLED_PLUGINS: $($UniqueIds -join ', ')"
exit 0