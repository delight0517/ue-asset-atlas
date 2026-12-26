<#
.SYNOPSIS
One-shot auto-setup for UE Asset Atlas, DCC bridges, Atlas Painter Mode, AI agent skills,
consent-based required app installation (Blender, Python, Git, Node), Tripo 3D connection check,
and connected-account sync (Key Harbor keyboard profile + plugin/login checklist).

NOTE: OAuth login for Google / GitHub and API keys for Tripo cannot be bypassed for security reasons.
This script automates everything else and never installs extra apps without explicit user consent.
#>
[CmdletBinding()]
param(
    [string]$InstallDir = (Join-Path $env:LOCALAPPDATA 'UEAssetAtlas\App'),
    [string]$AssetsDir = (Join-Path $env:LOCALAPPDATA 'UEAssetAtlas\Assets'),
    [string]$SkillsDir = (Join-Path $env:USERPROFILE '.gemini\config\skills'),
    [switch]$SkipAppInstall,
    [switch]$SkipKeyHarborSync,
    [switch]$SkipTripoCheck,
    [switch]$InstallMissingApps,
    [string[]]$Apps = @('blender', 'python', 'git', 'node'),
    [switch]$Interactive,
    [switch]$InstallThreeFBrowser
)

$ErrorActionPreference = 'Stop'
$ScriptDir = $PSScriptRoot
$StatusFile = Join-Path (Split-Path -Parent $InstallDir) 'setup-status.json'
$RawBase = 'https://raw.githubusercontent.com/delight0517/ue-asset-atlas/main'

function Ensure-ScriptFile {
    param([string]$FileName, [string]$RemoteUrl)
    $localPath = Join-Path $ScriptDir $FileName
    if (Test-Path $localPath) { return $localPath }
    $cachePath = Join-Path $AssetsDir $FileName
    New-Item -ItemType Directory -Force -Path $AssetsDir | Out-Null
    Invoke-WebRequest -Uri $RemoteUrl -OutFile $cachePath -UseBasicParsing
    return $cachePath
}

function Find-AppBinary {
    param([hashtable]$Spec)
    foreach ($cmd in $Spec.Commands) {
        $found = Get-Command $cmd -ErrorAction SilentlyContinue
        if ($found) {
            if ($cmd -eq 'python' -and $found.Source -match 'WindowsApps\\python\.exe$') {
                continue
            }
            return $found.Source
        }
    }
    foreach ($glob in $Spec.PathGlobs) {
        $expanded = [Environment]::ExpandEnvironmentVariables($glob)
        $hit = Get-Item -Path $expanded -ErrorAction SilentlyContinue | Sort-Object FullName -Descending | Select-Object -First 1
        if ($hit) { return $hit.FullName }
    }
    return $null
}

$actionsNeeded = @()

# 1. Install UE Asset Atlas + DCC bridges + Atlas Painter Mode + Skills
$appResult = $null
$exePath = Join-Path $InstallDir 'ue_asset_atlas.exe'
if (-not $SkipAppInstall -and -not (Test-Path $exePath)) {
    $installer = Ensure-ScriptFile -FileName 'install-ue-asset-atlas-agent.ps1' -RemoteUrl "$RawBase/install-ue-asset-atlas-agent.ps1"
    $rawApp = & $installer -InstallDir $InstallDir -AssetsDir $AssetsDir -SkillsDir $SkillsDir
    try { $appResult = ($rawApp | Out-String | ConvertFrom-Json) } catch { $appResult = @{ raw = ($rawApp | Out-String) } }
}

# 2. Detect (and with explicit consent, install) required external apps
$appCatalog = [ordered]@{
    blender = @{
        Name = 'Blender'
        WingetId = 'BlenderFoundation.Blender'
        DownloadUrl = 'https://www.blender.org/download/'
        Commands = @('blender')
        PathGlobs = @(
            '%ProgramFiles%\Blender Foundation\Blender*\blender.exe',
            '%LOCALAPPDATA%\Programs\Blender Foundation\Blender*\blender.exe'
        )
        RequiredFor = '3D modeling, FBX/GLB prep, Atlas Painter Mode add-on'
    }
    python = @{
        Name = 'Python 3.12'
        WingetId = 'Python.Python.3.12'
        DownloadUrl = 'https://www.python.org/downloads/windows/'
        Commands = @('python', 'py')
        PathGlobs = @(
            '%LOCALAPPDATA%\Programs\Python\Python3*\python.exe',
            '%ProgramFiles%\Python3*\python.exe'
        )
        RequiredFor = 'Automation tools, AI POV HUD, Unreal/Blender helper scripts'
    }
    git = @{
        Name = 'Git for Windows'
        WingetId = 'Git.Git'
        DownloadUrl = 'https://git-scm.com/download/win'
        Commands = @('git')
        PathGlobs = @(
            '%ProgramFiles%\Git\cmd\git.exe',
            '%LOCALAPPDATA%\Programs\Git\cmd\git.exe'
        )
        RequiredFor = 'Repository clone, source sync, version control'
    }
    node = @{
        Name = 'Node.js LTS'
        WingetId = 'OpenJS.NodeJS.LTS'
        DownloadUrl = 'https://nodejs.org/en/download'
        Commands = @('node')
        PathGlobs = @(
            '%ProgramFiles%\nodejs\node.exe'
        )
        RequiredFor = 'Optional web tools & MCP servers'
    }
}

$wingetAvailable = $null -ne (Get-Command 'winget' -ErrorAction SilentlyContinue)
$requiredAppsStatus = [ordered]@{}
$selectedApps = @($Apps | ForEach-Object { $_.ToLowerInvariant().Trim() } | Where-Object { $appCatalog.Contains($_) })

foreach ($appId in $selectedApps) {
    $spec = $appCatalog[$appId]
    $foundPath = Find-AppBinary -Spec $spec
    $installStatus = if ($foundPath) { 'already_installed' } else { 'missing' }

    if (-not $foundPath) {
        $doInstall = $false
        if ($InstallMissingApps) {
            $doInstall = $true
        } elseif ($Interactive) {
            $ans = Read-Host -Prompt "$($spec.Name) is missing ($($spec.RequiredFor)). Download and install via winget? [y/N]"
            if ($ans -match '^(y|yes)$') { $doInstall = $true }
        }

        if ($doInstall) {
            if ($wingetAvailable) {
                try {
                    & winget install --id $spec.WingetId --exact --source winget --accept-source-agreements --accept-package-agreements
                    if ($LASTEXITCODE -eq 0) {
                        $foundPath = Find-AppBinary -Spec $spec
                        $installStatus = 'installed_via_winget'
                    } else {
                        $installStatus = "winget_failed_exit_$LASTEXITCODE"
                        $actionsNeeded += "$($spec.Name) auto-install failed via winget (exit $LASTEXITCODE). Download manually: $($spec.DownloadUrl)"
                    }
                } catch {
                    $installStatus = 'winget_error'
                    $actionsNeeded += "$($spec.Name) auto-install error: $($_.Exception.Message). Download manually: $($spec.DownloadUrl)"
                }
            } else {
                $installStatus = 'winget_unavailable'
                $actionsNeeded += "winget not available to install $($spec.Name). Download manually: $($spec.DownloadUrl)"
            }
        } else {
            $installStatus = 'missing_awaiting_consent'
            $actionsNeeded += "$($spec.Name) is not installed ($($spec.RequiredFor)). Re-run with -InstallMissingApps (with user consent) or download: $($spec.DownloadUrl)"
        }
    }

    $requiredAppsStatus[$appId] = [ordered]@{
        name = $spec.Name
        installed = ($null -ne $foundPath)
        path = $foundPath
        wingetId = $spec.WingetId
        status = $installStatus
        downloadUrl = $spec.DownloadUrl
        requiredFor = $spec.RequiredFor
    }
}

# 3. Check GitHub CLI login & sync Key Harbor keyboard profile
$ghInstalled = $null -ne (Get-Command 'gh' -ErrorAction SilentlyContinue)
$ghLoggedIn = $false
$keyHarborResult = $null
if ($ghInstalled) {
    $null = gh auth status 2>&1
    if ($LASTEXITCODE -eq 0) {
        $ghLoggedIn = $true
        if (-not $SkipKeyHarborSync) {
            try {
                $khScript = Ensure-ScriptFile -FileName 'key-harbor-sync.ps1' -RemoteUrl "$RawBase/key-harbor-sync.ps1"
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

# 4. Check Google Drive CLI login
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

# 5. Check Tripo 3D routing mode (API if configured, otherwise 3F Browser / Web — no Blender required)
$tripoStatus = $null
if (-not $SkipTripoCheck) {
    try {
        $tripoScript = Ensure-ScriptFile -FileName 'tripo-connect.ps1' -RemoteUrl "$RawBase/tripo-connect.ps1"
        $tripoStatus = (& $tripoScript -Action status | ConvertFrom-Json)
        if (-not $tripoStatus.configured) {
            $browserLabel = if ($tripoStatus.browserFallback.threeFBrowserInstalled) { '3F Browser' } else { '3F Browser / web browser session' }
            $actionsNeeded += "Tripo API token not set (optional): AI agents will automatically use browser mode via $browserLabel (https://studio.tripo3d.ai/, no Blender connection required). To enable API mode later, add the Tripo 3D plugin or run .\tripo-connect.ps1 -Action set."
        }
    } catch {
        $tripoStatus = [ordered]@{ ok = $false; configured = $false; recommendedMode = 'browser'; error = $_.Exception.Message }
    }
}

# 6. Detect (and optionally install) 3F Browser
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

# 7. Detect installed Antigravity skills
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
    requiredApps = $requiredAppsStatus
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
    tripo = $tripoStatus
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
