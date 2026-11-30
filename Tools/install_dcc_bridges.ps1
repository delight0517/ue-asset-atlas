<#
.SYNOPSIS
Install the UE Asset Atlas Blender add-ons and Substance 3D Painter bridge from one click.
#>
[CmdletBinding()]
param(
    [switch]$SkipEnable
)

$ErrorActionPreference = 'Stop'
$RepoRoot = Split-Path -Parent $PSScriptRoot
$BlenderAppData = Join-Path $env:APPDATA 'Blender Foundation\Blender'
$Stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
$BlenderVersions = @()
$BlenderRoots = @(
    (Join-Path $env:ProgramFiles 'Blender Foundation'),
    (Join-Path $env:LOCALAPPDATA 'Programs\Blender Foundation')
)
foreach ($root in $BlenderRoots) {
    if (Test-Path -LiteralPath $root -PathType Container) {
        foreach ($install in Get-ChildItem -LiteralPath $root -Directory) {
            if ($install.Name -match '^Blender (\d+\.\d+)$' -and
                $Matches[1] -match '^(4\.[2-9]|[5-9]\.\d+)$' -and
                (Test-Path -LiteralPath (Join-Path $install.FullName 'blender.exe') -PathType Leaf)) {
                $BlenderVersions += $Matches[1]
            }
        }
    }
}
$BlenderVersions = @($BlenderVersions | Sort-Object -Unique { [version]$_ })
if ($BlenderVersions.Count -eq 0) {
    throw 'No supported Blender installation was found in Program Files or LocalAppData. Install Blender 4.2+ and retry.'
}

function Test-SameDirectory {
    param([string]$Source, [string]$Destination)
    if (-not (Test-Path -LiteralPath $Destination -PathType Container)) { return $false }
    $sourceFiles = @(Get-ChildItem -LiteralPath $Source -File -Recurse | Where-Object { $_.Extension -ne '.pyc' -and $_.FullName -notmatch '[\\/]__pycache__([\\/]|$)' })
    $destinationFiles = @(Get-ChildItem -LiteralPath $Destination -File -Recurse | Where-Object { $_.Extension -ne '.pyc' -and $_.FullName -notmatch '[\\/]__pycache__([\\/]|$)' })
    if ($sourceFiles.Count -ne $destinationFiles.Count) { return $false }
    foreach ($sourceFile in $sourceFiles) {
        $relative = $sourceFile.FullName.Substring($Source.Length).TrimStart('\')
        $destinationFile = Join-Path $Destination $relative
        if (-not (Test-Path -LiteralPath $destinationFile -PathType Leaf)) { return $false }
        $sourceHash = (Get-FileHash -LiteralPath $sourceFile.FullName -Algorithm SHA256).Hash
        $destinationHash = (Get-FileHash -LiteralPath $destinationFile -Algorithm SHA256).Hash
        if ($sourceHash -ne $destinationHash) { return $false }
    }
    return $true
}

function Install-AtlasDirectory {
    param([string]$Source, [string]$Destination)
    if (-not (Test-Path -LiteralPath $Source -PathType Container)) {
        throw "Bundled Blender add-on source is missing: $Source"
    }
    if (Test-SameDirectory -Source $Source -Destination $Destination) {
        Write-Output "Already current: $Destination"
        return
    }
    if (Test-Path -LiteralPath $Destination) {
        $backup = "$Destination.backup-$Stamp"
        Move-Item -LiteralPath $Destination -Destination $backup
        Write-Output "Previous add-on preserved: $backup"
    }
    New-Item -ItemType Directory -Path $Destination -Force | Out-Null
    Get-ChildItem -LiteralPath $Source -Force | Copy-Item -Destination $Destination -Recurse -Force
    if (-not (Test-SameDirectory -Source $Source -Destination $Destination)) {
        throw "Installed files did not match the bundled source: $Destination"
    }
    Write-Output "Installed: $Destination"
}

function Install-AtlasFile {
    param([string]$Source, [string]$Destination)
    if (-not (Test-Path -LiteralPath $Source -PathType Leaf)) {
        throw "Bundled bridge source is missing: $Source"
    }
    $destinationFolder = Split-Path -Parent $Destination
    New-Item -ItemType Directory -Path $destinationFolder -Force | Out-Null
    $sourceHash = (Get-FileHash -LiteralPath $Source -Algorithm SHA256).Hash
    if ((Test-Path -LiteralPath $Destination -PathType Leaf) -and
        (Get-FileHash -LiteralPath $Destination -Algorithm SHA256).Hash -eq $sourceHash) {
        Write-Output "Already current: $Destination"
        return
    }
    if (Test-Path -LiteralPath $Destination) {
        $backup = "$Destination.backup-$Stamp"
        Copy-Item -LiteralPath $Destination -Destination $backup
        Write-Output "Previous file preserved: $backup"
    }
    Copy-Item -LiteralPath $Source -Destination $Destination -Force
    if ((Get-FileHash -LiteralPath $Destination -Algorithm SHA256).Hash -ne $sourceHash) {
        throw "Installed file did not match the bundled source: $Destination"
    }
    Write-Output "Installed: $Destination"
}

$PackageAddons = @(
    'ue_asset_navigation_profiles',
    'zip_asset_drop_importer',
    'diamond_face_transform'
)
$ModuleAddons = @(
    'substance_painter_export',
    'uv_seam_autobake',
    'texture_group_outline'
)
$EnabledModules = @(
    'ue_asset_navigation_profiles',
    'zip_asset_drop_importer',
    'diamond_face_transform',
    'substance_painter_export',
    'uv_seam_autobake',
    'texture_group_outline'
)

foreach ($version in $BlenderVersions) {
    $addonRoot = Join-Path $BlenderAppData "$version\scripts\addons"
    New-Item -ItemType Directory -Path $addonRoot -Force | Out-Null
    foreach ($addon in $PackageAddons) {
        Install-AtlasDirectory -Source (Join-Path $RepoRoot "Tools\Blender\$addon") -Destination (Join-Path $addonRoot $addon)
    }
    foreach ($module in $ModuleAddons) {
        Install-AtlasFile -Source (Join-Path $RepoRoot "Integrations\Blender\$module.py") -Destination (Join-Path $addonRoot "$module.py")
    }
}

$painterPluginSource = Join-Path $RepoRoot 'Integrations\SubstancePainter\blender_live_link.py'
$painterPluginDestination = Join-Path $env:USERPROFILE 'Documents\Adobe\Adobe Substance 3D Painter\python\plugins\blender_live_link.py'
Install-AtlasFile -Source $painterPluginSource -Destination $painterPluginDestination

$runningBlender = @(Get-Process -Name blender -ErrorAction SilentlyContinue)
if ($SkipEnable) {
    Write-Output 'Blender add-on files are installed. Automatic enable was skipped by request.'
}
elseif ($runningBlender.Count -gt 0) {
    Write-Output 'Blender is open. Add-on files are installed; restart Blender to load them. Its current preferences and scene were left untouched.'
}
else {
    $moduleJson = ConvertTo-Json -InputObject $EnabledModules -Compress
    foreach ($version in $BlenderVersions) {
        $exeCandidates = @(
            (Join-Path $env:ProgramFiles "Blender Foundation\Blender $version\blender.exe"),
            (Join-Path $env:LOCALAPPDATA "Programs\Blender Foundation\Blender $version\blender.exe")
        )
        $blenderExe = $exeCandidates | Where-Object { Test-Path -LiteralPath $_ -PathType Leaf } | Select-Object -First 1
        if (-not $blenderExe) {
            throw "Blender $version was detected but its executable was not found in the supported install locations. Add-on files were installed; automatic activation did not complete."
        }
        $pythonScriptPath = Join-Path $env:TEMP ("UEAssetAtlasEnableAddons-$PID-" + [guid]::NewGuid().ToString('N') + '.py')
        $standardOutputPath = "$pythonScriptPath.stdout.log"
        $standardErrorPath = "$pythonScriptPath.stderr.log"
        $pythonScript = @"
import bpy, addon_utils
names = $moduleJson
for name in names:
    addon_utils.enable(name, default_set=True, persistent=True)
missing = [name for name in names if name not in bpy.context.preferences.addons]
assert not missing, 'Enable failed: ' + ','.join(missing)
bpy.ops.wm.save_userpref()
print('UE_ASSET_ATLAS_ADDONS_ENABLED_OK')
"@
        [System.IO.File]::WriteAllText($pythonScriptPath, $pythonScript, [System.Text.UTF8Encoding]::new($false))
        $process = Start-Process -FilePath $blenderExe -ArgumentList @('--background', '--python', "`"$pythonScriptPath`"") -PassThru -Wait -WindowStyle Hidden -RedirectStandardOutput $standardOutputPath -RedirectStandardError $standardErrorPath
        $enableOutput = @()
        if (Test-Path -LiteralPath $standardOutputPath) { $enableOutput += @(Get-Content -LiteralPath $standardOutputPath) }
        if (Test-Path -LiteralPath $standardErrorPath) { $enableOutput += @(Get-Content -LiteralPath $standardErrorPath) }
        foreach ($line in $enableOutput) { Write-Output $line }
        if ($process.ExitCode -ne 0 -or ($enableOutput -join [Environment]::NewLine) -notmatch 'UE_ASSET_ATLAS_ADDONS_ENABLED_OK') {
            throw "Blender $version add-ons were copied but automatic activation failed (exit $($process.ExitCode)). Logs retained at $standardOutputPath and $standardErrorPath."
        }
        Remove-Item -LiteralPath @($pythonScriptPath, $standardOutputPath, $standardErrorPath) -Force -ErrorAction SilentlyContinue
        Write-Output "Enabled and saved Blender $version add-on preferences."
    }
}

Write-Output ''
Write-Output "One-click DCC install complete for Blender: $($BlenderVersions -join ', ')"
Write-Output "The legacy UvSquares Blender 2.80 branch was intentionally left out; it is not compatible with the installed Blender 5.0."
Write-Output 'In Substance Painter, enable Python > Plugins > blender_live_link once.'


