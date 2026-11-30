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
    'uv_seam_autobake',
    'texture_group_outline',
    'diamond_face_transform',
    'plane_sweep_select',
    'clean_stray_vertices',
    'blend_drop_importer',
    'auto_uv_texture_preview',
    'select_holes_4key',
    'substance_painter_mode',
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
$Versions = @()
if (Test-Path $BlenderAppData) {
    $Versions = @(Get-ChildItem -Path $BlenderAppData -Directory -ErrorAction SilentlyContinue | Select-Object -ExpandProperty Name)
}
if (-not $Versions -or $Versions.Count -eq 0) {
    $Versions = @('5.0')
}

$SingleFilePlugins = @(
    'substance_painter_export',
    'uv_seam_autobake',
    'texture_group_outline',
    'plane_sweep_select',
    'clean_stray_vertices',
    'blend_drop_importer',
    'auto_uv_texture_preview',
    'select_holes_4key',
    'substance_painter_mode'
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

$UniqueIds = @($InstalledNames | Select-Object -Unique)
if (-not $SkipEnable -and $UniqueIds.Count -gt 0) {
    $BlenderExe = $null
    $candidates = @(
        'C:\Program Files\Blender Foundation\Blender 5.0\blender.exe',
        'C:\Program Files\Blender Foundation\Blender 4.4\blender.exe',
        'C:\Program Files\Blender Foundation\Blender 4.3\blender.exe',
        'C:\Program Files\Blender Foundation\Blender 4.2\blender.exe'
    )
    foreach ($c in $candidates) {
        if (Test-Path $c) { $BlenderExe = $c; break }
    }
    if (-not $BlenderExe) {
        $found = Get-ChildItem 'C:\Program Files\Blender Foundation\Blender *\blender.exe' -ErrorAction SilentlyContinue | Sort-Object FullName -Descending | Select-Object -First 1
        if ($found) { $BlenderExe = $found.FullName }
    }
    if (-not $BlenderExe) {
        $cmd = Get-Command blender -ErrorAction SilentlyContinue
        if ($cmd) { $BlenderExe = $cmd.Source }
    }
    if ($BlenderExe -and (Test-Path $BlenderExe)) {
        try {
            $pyList = ($UniqueIds | ForEach-Object { "'$_'" }) -join ','
            & $BlenderExe -b --python-expr "import bpy, addon_utils; [addon_utils.enable(n, default_set=True, persistent=True) for n in [$pyList]]; bpy.ops.wm.save_userpref(); print('ENABLED_SELECTED:', [$pyList])" 2>&1 | Out-Null
        } catch {
            Write-Warning "Blender headless addon enable skipped: $_"
        }
    }
}

Write-Output "INSTALLED_PLUGINS: $($UniqueIds -join ', ')"
exit 0
