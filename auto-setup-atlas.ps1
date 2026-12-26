<#
.SYNOPSIS
One-shot auto-setup for UE Asset Atlas, DCC bridges, Atlas Painter Mode, AI agent skills,
and connected-account sync (Key Harbor keyboard profile + plugin/login checklist).

NOTE: OAuth login for Google / GitHub cannot be bypassed for security reasons.
This script automates everything else and tells you in one place if any single sign-in is still needed.
#>
[CmdletBinding()]
param(
    [string]$InstallDir = (Join-Path $env:LOCALAPPDATA 'UEAssetAtlas\App'),
    [string]$AssetsDir = (Join-Path $env:LOCALAPPDATA 'UEAssetAtlas\Assets'),
    [string]$SkillsDir = (Join-Path $env:USERPROFILE '.gemini\config\skills'),
    [switch]$SkipAppInstall,
    [switch]$SkipKeyHarborSync,
    [switch]$InstallThreeFBrowser
)

$ErrorActionPreference = 'Stop'
$ScriptDir = $PSScriptRoot
$StatusFile = Join-Path (Split-Path -Parent $InstallDir) 'setup-status.json'

function Ensure-ScriptFile {
    param([string]$FileName, [string]$RemoteUrl)
    $localPath = Join-Path $ScriptDir $FileName
    if (Test-Path $localPath) { return $localPath }
    $cachePath = Join-Path $AssetsDir $FileName
    New-Item -ItemType Directory -Force -Path $AssetsDir | Out-Null
    Invoke-WebRequest -Uri $RemoteUrl -OutFile $cachePath -UseBasicParsing
    return $cachePath
}

$actionsNeeded = @()

# 1. Install UE Asset Atlas + DCC bridges + Atlas Painter Mode + Skills
$appResult = $null
$exePath = Join-Path $InstallDir 'ue_asset_atlas.exe'
if (-not $SkipAppInstall -and -not (Test-Path $exePath)) {
    $installer = Ensure-ScriptFile -FileName 'install-ue-asset-atlas-agent.ps1' -RemoteUrl 'https://raw.githubusercontent.com/delight0517/ue-asset-atlas/main/install-ue-asset-atlas-agent.ps1'
    $rawApp = & $installer -InstallDir $InstallDir -AssetsDir $AssetsDir -SkillsDir $SkillsDir
    try { $appResult = ($rawApp | Out-String | ConvertFrom-Json) } catch { $appResult = @{ raw = ($rawApp | Out-String) } }
}

# 2. Check GitHub CLI login & sync Key Harbor keyboard profile
$ghInstalled = $null -ne (Get-Command 'gh' -ErrorAction SilentlyContinue)
$ghLoggedIn = $false
$keyHarborResult = $null
if ($ghInstalled) {
    $null = gh auth status 2>&1
    if ($LASTEXITCODE -eq 0) {
        $ghLoggedIn = $true
        if (-not $SkipKeyHarborSync) {
            try {
                $khScript = Ensure-ScriptFile -FileName 'key-harbor-sync.ps1' -RemoteUrl 'https://raw.githubusercontent.com/delight0517/ue-asset-atlas/main/key-harbor-sync.ps1'
                $keyHarborResult = (& $khScript -Action pull | ConvertFrom-Json)
            } catch {
                $keyHarborResult = [ordered]@{ ok = $false; error = $_.Exception.Message }
            }
        }
    } else {
        $actionsNeeded += 'Sign in to GitHub in Antigravity: Plugins > GitHub > Accounts (needed for Key Harbor sync & private repos)'
    }
} else {
    $actionsNeeded += 'Install GitHub plugin in Antigravity (provides gh CLI + OAuth login)'
}

# 3. Check Google Drive CLI login
$gdriveInstalled = $null -ne (Get-Command 'gdrive' -ErrorAction SilentlyContinue)
$gdriveLoggedIn = $false
if ($gdriveInstalled) {
    try {
        $null = gdrive readonly quota 2>&1
        if ($LASTEXITCODE -eq 0) { $gdriveLoggedIn = $true }
        else { $actionsNeeded += 'Sign in to Google Drive in Antigravity: Plugins > Google Drive > Accounts' }
    } catch {
        $actionsNeeded += 'Sign in to Google Drive in Antigravity: Plugins > Google Drive > Accounts'
    }
} else {
    $actionsNeeded += 'Install Google Drive plugin in Antigravity (provides gdrive CLI + OAuth login)'
}

# 4. Detect (and optionally install) 3F Browser
$threeFCandidates = @(
    (Join-Path $env:LOCALAPPDATA '3F.Browser\3F.Browser.exe'),
    (Join-Path $env:LOCALAPPDATA 'Programs\3F.Browser\3F.Browser.exe'),
    (Join-Path $env:ProgramFiles '3F.Browser\3F.Browser.exe')
)
$threeFPath = $threeFCandidates | Where-Object { Test-Path $_ } | Select-Object -First 1
$threeFInstallStatus = if ($threeFPath) { 'already_installed' } else { 'not_installed' }
$threeFWindowsAsset = $null

if (-not $threeFPath -and $InstallThreeFBrowser) {
    try {
        $rel = Invoke-RestMethod -Uri 'https://api.github.com/repos/delight0517/3F.Browser/releases/latest' -Headers @{ 'User-Agent' = 'UEAssetAtlas-AutoSetup' } -ErrorAction Stop
        $asset = $rel.assets | Where-Object { $_.name -match '\.(exe|zip)$' -and $_.name -notmatch 'macOS|darwin' } | Select-Object -First 1
        if ($asset) {
            $threeFWindowsAsset = $asset.browser_download_url
            $dstFile = Join-Path $AssetsDir $asset.name
            New-Item -ItemType Directory -Force -Path $AssetsDir | Out-Null
            Invoke-WebRequest -Uri $asset.browser_download_url -OutFile $dstFile -UseBasicParsing
            if ($asset.name -match '\.zip$') {
                $threeFOut = Join-Path $env:LOCALAPPDATA '3F.Browser'
                Expand-Archive -Path $dstFile -DestinationPath $threeFOut -Force
                $threeFInstallStatus = "downloaded_and_extracted:$threeFOut"
            } else {
                $threeFInstallStatus = "downloaded_installer:$dstFile"
            }
        } else {
            $threeFInstallStatus = 'no_windows_release_asset_yet'
            $actionsNeeded += '3F.Browser has no Windows release binary yet: build from https://github.com/delight0517/3F.Browser (macOS release: https://github.com/delight0517-art/3f-browser/releases/latest)'
        }
    } catch {
        $threeFInstallStatus = 'no_windows_release_yet'
        $actionsNeeded += '3F.Browser Windows release not published yet: https://github.com/delight0517/3F.Browser (macOS release: https://github.com/delight0517-art/3f-browser/releases/latest)'
    }
}

# 5. Detect installed Antigravity skills
$installedSkills = @()
if (Test-Path $SkillsDir) {
    $installedSkills = @(Get-ChildItem -Path $SkillsDir -Directory -ErrorAction SilentlyContinue | Select-Object -ExpandProperty Name)
}

$summary = [ordered]@{
    ok = (Test-Path $exePath)
    checkedAtUtc = (Get-Date).ToUniversalTime().ToString('o')
    app = [ordered]@{
        installed = (Test-Path $exePath)
        exePath = $exePath
        installResult = $appResult
    }
    skills = [ordered]@{
        dir = $SkillsDir
        installed = $installedSkills
    }
    auth = [ordered]@{
        githubCliInstalled = $ghInstalled
        githubLoggedIn = $ghLoggedIn
        gdriveCliInstalled = $gdriveInstalled
        gdriveLoggedIn = $gdriveLoggedIn
    }
    threeFBrowser = [ordered]@{
        installed = ($null -ne $threeFPath)
        exePath = $threeFPath
        status = $threeFInstallStatus
        windowsAssetUrl = $threeFWindowsAsset
        windowsRepo = 'https://github.com/delight0517/3F.Browser'
        macOSRelease = 'https://github.com/delight0517-art/3f-browser/releases/latest'
    }
    keyHarborSync = $keyHarborResult
    actionsNeeded = $actionsNeeded
}

$parentDir = Split-Path -Parent $StatusFile
if ($parentDir) { New-Item -ItemType Directory -Force -Path $parentDir | Out-Null }
$jsonOut = $summary | ConvertTo-Json -Depth 6
Set-Content -Path $StatusFile -Value $jsonOut -Encoding UTF8
$jsonOut
