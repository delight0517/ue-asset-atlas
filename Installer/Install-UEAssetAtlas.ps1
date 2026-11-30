<#
.SYNOPSIS
Installs UE Asset Atlas (Rust unified app + Blender/Substance Painter bridges),
creates Desktop & Start Menu shortcuts, and registers Windows Add/Remove Programs entry.
#>
[CmdletBinding()]
param(
    [string]$InstallDir = (Join-Path $env:LOCALAPPDATA 'UEAssetAtlas\App'),
    [switch]$SkipShortcuts
)

$ErrorActionPreference = 'Stop'
$PackageRoot = Split-Path -Parent $PSScriptRoot

Write-Output "Installing UE Asset Atlas to: $InstallDir"
New-Item -ItemType Directory -Force -Path $InstallDir | Out-Null

foreach ($item in 'ue_asset_atlas.exe', 'ue_asset_atlas.ico', 'Install-UE-Asset-Atlas.bat', 'Uninstall-UE-Asset-Atlas.bat', 'BlackLionAssetArchive.uplugin', 'README.md', 'LICENSE') {
    $src = Join-Path $PackageRoot $item
    if (Test-Path $src) {
        Copy-Item -Force $src (Join-Path $InstallDir $item)
    }
}

foreach ($dir in 'website', 'Integrations', 'Tools', 'Installer', 'UnrealHost', 'Source', 'Config', 'Content') {
    $srcDir = Join-Path $PackageRoot $dir
    if (Test-Path $srcDir) {
        $dstDir = Join-Path $InstallDir $dir
        Copy-Item -Recurse -Force $srcDir $dstDir -ErrorAction SilentlyContinue
    }
}

# Install DCC bridges (Blender & Substance Painter)
$dccScript = Join-Path $InstallDir 'Tools\install_dcc_bridges.ps1'
if (Test-Path $dccScript) {
    & $dccScript
}

$ExePath = Join-Path $InstallDir 'ue_asset_atlas.exe'
$IcoPath = Join-Path $InstallDir 'ue_asset_atlas.ico'
$UninstBat = Join-Path $InstallDir 'Uninstall-UE-Asset-Atlas.bat'

if (-not $SkipShortcuts) {
    $sh = New-Object -ComObject WScript.Shell
    $desktopLnk = Join-Path ([Environment]::GetFolderPath('Desktop')) 'UE Asset Atlas.lnk'
    $startLnk = Join-Path ([Environment]::GetFolderPath('Programs')) 'UE Asset Atlas.lnk'
    foreach ($lnkPath in $desktopLnk, $startLnk) {
        $lnk = $sh.CreateShortcut($lnkPath)
        $lnk.TargetPath = $ExePath
        $lnk.WorkingDirectory = $InstallDir
        if (Test-Path $IcoPath) { $lnk.IconLocation = "$IcoPath, 0" }
        $lnk.Description = 'UE Asset Atlas (Unified Rust + Unreal 5.8 + Blender/Painter Bridge)'
        $lnk.Save()
    }
}

# Register Windows Uninstall entry
$RegPath = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\UEAssetAtlas'
New-Item -Path $RegPath -Force | Out-Null
Set-ItemProperty -Path $RegPath -Name 'DisplayName' -Value 'UE Asset Atlas'
Set-ItemProperty -Path $RegPath -Name 'DisplayVersion' -Value '1.0.0'
Set-ItemProperty -Path $RegPath -Name 'Publisher' -Value 'BlackLion / delight0517 (MIT Open Source)'
Set-ItemProperty -Path $RegPath -Name 'InstallLocation' -Value $InstallDir
Set-ItemProperty -Path $RegPath -Name 'DisplayIcon' -Value $IcoPath
Set-ItemProperty -Path $RegPath -Name 'UninstallString' -Value "`"$UninstBat`""
Set-ItemProperty -Path $RegPath -Name 'NoModify' -Value 1 -Type DWord
Set-ItemProperty -Path $RegPath -Name 'NoRepair' -Value 1 -Type DWord

Write-Output "UE_ASSET_ATLAS_INSTALLED_OK: $InstallDir"
