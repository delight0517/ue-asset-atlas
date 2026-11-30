<#
.SYNOPSIS
Installs UE Asset Atlas (Rust unified app + Blender/Substance Painter bridges),
creates Desktop & Start Menu shortcuts, and registers Windows Add/Remove Programs entry.
#>
[CmdletBinding()]
param(
    [string]$InstallDir = (Join-Path $env:LOCALAPPDATA 'UEAssetAtlas\App'),
    [switch]$SkipShortcuts,
    [switch]$SkipDccAutoEnable
)

$ErrorActionPreference = 'Stop'
$PackageRoot = Split-Path -Parent $PSScriptRoot

$IsUpgrade = Test-Path (Join-Path $InstallDir 'ue_asset_atlas.exe')

Get-Process 'ue_asset_atlas' -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue
Start-Sleep -Milliseconds 400

Write-Output "Installing UE Asset Atlas to: $InstallDir (upgrade=$IsUpgrade)"
New-Item -ItemType Directory -Force -Path $InstallDir | Out-Null

foreach ($item in 'ue_asset_atlas.exe', 'ue_asset_atlas.ico', 'Install-UE-Asset-Atlas.bat', 'Uninstall-UE-Asset-Atlas.bat', 'BlackLionAssetArchive.uplugin', 'README.md', 'LICENSE') {
    $src = Join-Path $PackageRoot $item
    if (Test-Path $src) {
        Copy-Item -Force $src (Join-Path $InstallDir $item)
    }
}

foreach ($dir in 'website', 'Integrations', 'Tools', 'Installer', 'UnrealHost', 'Source', 'Content') {
    $srcDir = Join-Path $PackageRoot $dir
    if (Test-Path $srcDir) {
        $dstDir = Join-Path $InstallDir $dir
        New-Item -ItemType Directory -Force -Path $dstDir | Out-Null
        Copy-Item -Recurse -Force "$srcDir\*" $dstDir -ErrorAction SilentlyContinue
    }
}

# Preserve user-modified Config files on reinstall/upgrade
$cfgSrc = Join-Path $PackageRoot 'Config'
if (Test-Path $cfgSrc) {
    $cfgDst = Join-Path $InstallDir 'Config'
    New-Item -ItemType Directory -Force -Path $cfgDst | Out-Null
    Get-ChildItem -Path $cfgSrc -Recurse -File -ErrorAction SilentlyContinue | ForEach-Object {
        $rel = $_.FullName.Substring($cfgSrc.Length).TrimStart('\', '/')
        $targetFile = Join-Path $cfgDst $rel
        if (-not (Test-Path $targetFile)) {
            $targetParent = Split-Path -Parent $targetFile
            if ($targetParent) { New-Item -ItemType Directory -Force -Path $targetParent | Out-Null }
            Copy-Item -Force $_.FullName $targetFile -ErrorAction SilentlyContinue
        }
    }
}

# Install DCC bridges (Blender & Substance Painter) — preserve existing Blender userpref on reinstall
$dccScript = Join-Path $InstallDir 'Tools\install_dcc_bridges.ps1'
if (-not $SkipDccAutoEnable -and (Test-Path $dccScript)) {
    try {
        if ($IsUpgrade) {
            & $dccScript -SkipEnable
        } else {
            & $dccScript
        }
    } catch {
        Write-Warning "DCC bridge setup warning (non-fatal): $_"
    }
} elseif ($SkipDccAutoEnable) {
    Write-Output "SKIPPED_DCC_AUTO_ENABLE (selective mode)"
}

$ExePath = Join-Path $InstallDir 'ue_asset_atlas.exe'
$IcoPath = Join-Path $InstallDir 'ue_asset_atlas.ico'
$UninstBat = Join-Path $InstallDir 'Uninstall-UE-Asset-Atlas.bat'

if (-not $SkipShortcuts) {
    try {
        $sh = New-Object -ComObject WScript.Shell
        $desktopDir = [Environment]::GetFolderPath('Desktop')
        $programsDir = [Environment]::GetFolderPath('Programs')
        $shortcutTargets = @()
        if ($desktopDir -and (Test-Path $desktopDir)) {
            $shortcutTargets += (Join-Path $desktopDir 'UE Asset Atlas.lnk')
        }
        if ($programsDir -and (Test-Path $programsDir)) {
            $shortcutTargets += (Join-Path $programsDir 'UE Asset Atlas.lnk')
        }
        foreach ($lnkPath in $shortcutTargets) {
            $lnk = $sh.CreateShortcut($lnkPath)
            $lnk.TargetPath = $ExePath
            $lnk.WorkingDirectory = $InstallDir
            if (Test-Path $IcoPath) { $lnk.IconLocation = "$IcoPath, 0" }
            $lnk.Description = 'UE Asset Atlas (Unified Rust + Unreal 5.8 + Blender/Painter Bridge)'
            $lnk.Save()
        }
    } catch {
        Write-Warning "Shortcut creation warning (non-fatal): $_"
    }
}

# Register Windows Uninstall entry
try {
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
} catch {
    Write-Warning "Uninstall registry warning (non-fatal): $_"
}

Write-Output "UE_ASSET_ATLAS_INSTALLED_OK: $InstallDir"
exit 0
