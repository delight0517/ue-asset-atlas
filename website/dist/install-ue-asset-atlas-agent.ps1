<#
.SYNOPSIS
Agent-friendly one-command installer for UE Asset Atlas (Windows).
No Git or GitHub authentication required. Verifies SHA256 digests and outputs JSON.
#>
[CmdletBinding()]
param(
    [string]$InstallDir = (Join-Path $env:LOCALAPPDATA 'UEAssetAtlas\App'),
    [string]$AssetsDir = (Join-Path $env:LOCALAPPDATA 'UEAssetAtlas\Assets'),
    [string]$SkillsDir = (Join-Path $env:USERPROFILE '.gemini\config\skills'),
    [switch]$SkipSkills,
    [switch]$SkipShortcuts,
    [switch]$SkipDccAutoEnable,
    [switch]$SyncKeyHarbor
)

$ErrorActionPreference = 'Stop'

$appUrl = 'https://github.com/delight0517/ue-asset-atlas/releases/download/v1.0.0/UE-Asset-Atlas-v1.0.0-Windows.zip'
$appSha256 = '8bedf1fd744939315967d9aa4684eaf496c17a58ae33e84675f533c5bc913fa6'

$painterUrl = 'https://github.com/delight0517/ue-asset-atlas/releases/download/atlas-painter-mode-v1.0.0/atlas-painter-mode-1.0.0.zip'
$painterSha256 = '024f20441c268a28cc4de1696b97fb369d0faedacd222330afd84a8866c1aea2'

$srcUrl = 'https://github.com/delight0517/ue-asset-atlas/archive/refs/heads/main.zip'

$tmpRoot = Join-Path $env:TEMP ("ue-asset-atlas-agent-" + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Force -Path $tmpRoot, $AssetsDir | Out-Null

function Assert-Sha256 {
    param([string]$FilePath, [string]$Expected)
    $actual = (Get-FileHash -Path $FilePath -Algorithm SHA256).Hash.ToLowerInvariant()
    if ($actual -ne $Expected.ToLowerInvariant()) {
        throw "SHA256 mismatch for $FilePath. Expected=$Expected Actual=$actual"
    }
}

try {
    # 1. Download & verify Windows release ZIP
    $appZip = Join-Path $tmpRoot 'UE-Asset-Atlas-v1.0.0-Windows.zip'
    Invoke-WebRequest -Uri $appUrl -OutFile $appZip -UseBasicParsing
    Assert-Sha256 -FilePath $appZip -Expected $appSha256

    $appExtract = Join-Path $tmpRoot 'app'
    Expand-Archive -Path $appZip -DestinationPath $appExtract -Force

    # 2. Download & verify Atlas Painter Mode standalone ZIP
    $painterZip = Join-Path $AssetsDir 'atlas-painter-mode-1.0.0.zip'
    Invoke-WebRequest -Uri $painterUrl -OutFile $painterZip -UseBasicParsing
    Assert-Sha256 -FilePath $painterZip -Expected $painterSha256

    # 3. Run bundled installer
    $installerScript = Join-Path $appExtract 'Installer\Install-UEAssetAtlas.ps1'
    $instArgs = @{ InstallDir = $InstallDir }
    if ($SkipShortcuts) { $instArgs['SkipShortcuts'] = $true }
    if ($SkipDccAutoEnable) { $instArgs['SkipDccAutoEnable'] = $true }
    & $installerScript @instArgs | Out-Host

    # 4. Optionally install agent skills
    $installedSkills = @()
    if (-not $SkipSkills) {
        $srcZip = Join-Path $tmpRoot 'source.zip'
        $srcExtract = Join-Path $tmpRoot 'src'
        Invoke-WebRequest -Uri $srcUrl -OutFile $srcZip -UseBasicParsing
        Expand-Archive -Path $srcZip -DestinationPath $srcExtract -Force
        $skillsSrc = Join-Path $srcExtract 'ue-asset-atlas-main\skills'
        if (Test-Path $skillsSrc) {
            New-Item -ItemType Directory -Force -Path $SkillsDir | Out-Null
            Copy-Item -Recurse -Force (Join-Path $skillsSrc '*') $SkillsDir
            $installedSkills = @(Get-ChildItem -Path $skillsSrc -Directory | Select-Object -ExpandProperty Name)
        }
    }

    # 5. Optional: restore Key Harbor keyboard profile from signed-in GitHub account
    $keyHarborSync = $null
    if ($SyncKeyHarbor) {
        $syncScript = Join-Path $AssetsDir 'key-harbor-sync.ps1'
        if (-not (Test-Path $syncScript)) {
            $syncUrl = 'https://raw.githubusercontent.com/delight0517/ue-asset-atlas/main/key-harbor-sync.ps1'
            try { Invoke-WebRequest -Uri $syncUrl -OutFile $syncScript -UseBasicParsing } catch {}
        }
        if (Test-Path $syncScript) {
            try {
                $keyHarborSync = (& $syncScript -Action pull | ConvertFrom-Json)
            } catch {
                $keyHarborSync = [ordered]@{ ok = $false; error = $_.Exception.Message }
            }
        }
    }

    $result = [ordered]@{
        ok = (Test-Path (Join-Path $InstallDir 'ue_asset_atlas.exe'))
        version = '1.0.0'
        installDir = $InstallDir
        exePath = (Join-Path $InstallDir 'ue_asset_atlas.exe')
        atlasPainterAddonZip = $painterZip
        skillsDir = if ($SkipSkills) { $null } else { $SkillsDir }
        installedSkills = $installedSkills
        keyHarborSync = $keyHarborSync
    }
    $result | ConvertTo-Json -Depth 4
} finally {
    Remove-Item -Recurse -Force $tmpRoot -ErrorAction SilentlyContinue
}
