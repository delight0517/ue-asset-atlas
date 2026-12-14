<#
.SYNOPSIS
Builds the UE Asset Atlas Windows installer and payload without stopping or replacing a running app.
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [ValidatePattern('^v\d+\.\d+\.\d+$')]
    [string]$Tag,
    [string]$Repo = "delight0517/ue-asset-atlas",
    [string]$OutputDirectory,
    [switch]$SkipUpload
)

$ErrorActionPreference = 'Stop'
$RepoRoot = Split-Path -Parent $PSScriptRoot
$RustDir = Join-Path $RepoRoot 'RustApp'
$CargoToml = Join-Path $RustDir 'Cargo.toml'
$TargetDir = if ($env:CARGO_TARGET_DIR) { Join-Path $env:CARGO_TARGET_DIR 'release' } else { Join-Path $RustDir 'target\release' }
$manifest = Get-Content -LiteralPath $CargoToml -Raw
if ($Repo -ne 'delight0517/ue-asset-atlas') { throw "The Atlas release target is fixed to delight0517/ue-asset-atlas." }
if ($manifest -notmatch '(?m)^version[ ]*=[ ]*"(?<version>[0-9]+[.][0-9]+[.][0-9]+)"' -or ('v' + $Matches.version) -ne $Tag) {
    throw "The app version in Cargo.toml must match release tag $Tag."
}
$SidePanelDir = Join-Path $RepoRoot 'Tools\WindowsSidePanel'
$SidePanelCargo = Join-Path $SidePanelDir 'stardesk_taskbar_guard\Cargo.toml'
$Stage = Join-Path $env:TEMP ("ue_atlas_rel_" + [Guid]::NewGuid().ToString('N'))
$TempZip = Join-Path $env:TEMP ("UE-Asset-Atlas-" + [Guid]::NewGuid().ToString('N') + '.zip')
if ([string]::IsNullOrWhiteSpace($OutputDirectory)) {
    $OutputDirectory = Join-Path $env:TEMP ("ue_atlas_dist_" + [Guid]::NewGuid().ToString('N'))
}
$OutputDirectory = [IO.Path]::GetFullPath($OutputDirectory)

$PayloadZip = Join-Path $RustDir 'payload.zip'
$CreatedPayloadZip = $false

New-Item -ItemType Directory -Force -Path $Stage, $OutputDirectory | Out-Null

try {
    Write-Output "[1/5] Building Atlas app and Windows Side Panel guard..."
    & cargo build --release --bin ue_asset_atlas --manifest-path $CargoToml
    if ($LASTEXITCODE -ne 0) { throw "Atlas release build failed." }
    if (Test-Path -LiteralPath $SidePanelCargo) {
        & cargo build --release --manifest-path $SidePanelCargo
        if ($LASTEXITCODE -ne 0) { throw "Windows Side Panel guard build failed." }
    }

    $AppExe = Join-Path $TargetDir 'ue_asset_atlas.exe'
    $GuardExeSrc = Join-Path $TargetDir 'stardesk_taskbar_guard.exe'
    if (-not (Test-Path -LiteralPath $GuardExeSrc)) {
        $GuardExeSrc = Join-Path $SidePanelDir 'stardesk_taskbar_guard\target\release\stardesk_taskbar_guard.exe'
    }
    if (-not (Test-Path -LiteralPath $AppExe)) {
        throw "Expected ue_asset_atlas.exe release binary was not produced."
    }
    Copy-Item -LiteralPath $AppExe -Destination (Join-Path $Stage 'ue_asset_atlas.exe')

    Write-Output "[2/5] Packaging standalone Windows Side Panel bundle..."
    $SidePanelZipOut = Join-Path $OutputDirectory "UE-Asset-Atlas-SidePanel-$Tag-Windows.zip"
    $BuildSidePanelScript = Join-Path $SidePanelDir 'build_side_panel_bundle.ps1'
    if (Test-Path -LiteralPath $BuildSidePanelScript) {
        $null = & $BuildSidePanelScript -OutputZip $SidePanelZipOut -SkipBuild
        if ($LASTEXITCODE -ne 0 -or -not (Test-Path -LiteralPath $SidePanelZipOut)) {
            throw "Windows Side Panel bundle packaging failed."
        }
    }

    Write-Output "[3/5] Staging application payload..."
    foreach ($f in 'ue_asset_atlas.ico', 'Install-UE-Asset-Atlas.bat', 'Uninstall-UE-Asset-Atlas.bat', 'BlackLionAssetArchive.uplugin', 'README.md', 'LICENSE') {
        $src = Join-Path $RepoRoot $f
        if (Test-Path -LiteralPath $src) { Copy-Item -LiteralPath $src -Destination (Join-Path $Stage $f) }
    }
    foreach ($d in 'website', 'Integrations', 'Tools', 'Installer', 'Source', 'Config') {
        $src = Join-Path $RepoRoot $d
        if (Test-Path -LiteralPath $src) {
            $dst = Join-Path $Stage $d
            New-Item -ItemType Directory -Force -Path $dst | Out-Null
            Copy-Item -Recurse -Force (Join-Path $src '*') $dst -ErrorAction SilentlyContinue
        }
    }
    if (Test-Path -LiteralPath $GuardExeSrc) {
        $stageWsp = Join-Path $Stage 'Tools\WindowsSidePanel'
        New-Item -ItemType Directory -Force -Path $stageWsp | Out-Null
        Copy-Item -LiteralPath $GuardExeSrc -Destination (Join-Path $stageWsp 'stardesk_taskbar_guard.exe') -Force
    }
    if (Test-Path -LiteralPath $SidePanelZipOut) {
        $stageDl = Join-Path $Stage 'website\dist\downloads'
        New-Item -ItemType Directory -Force -Path $stageDl | Out-Null
        Copy-Item -LiteralPath $SidePanelZipOut -Destination (Join-Path $stageDl 'UE-Asset-Atlas-SidePanel-Windows.zip') -Force
    }
    Get-ChildItem -Path $Stage -Recurse -Directory -Filter '__pycache__' -ErrorAction SilentlyContinue | Remove-Item -Recurse -Force -ErrorAction SilentlyContinue
    Get-ChildItem -Path $Stage -Recurse -File -Filter '*.pyc' -ErrorAction SilentlyContinue | Remove-Item -Force -ErrorAction SilentlyContinue
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    [System.IO.Compression.ZipFile]::CreateFromDirectory($Stage, $TempZip, [System.IO.Compression.CompressionLevel]::Optimal, $false)

    Write-Output "[4/5] Building embedded Windows installer and preparing release files..."
    Copy-Item -LiteralPath $TempZip -Destination $PayloadZip -Force
    $CreatedPayloadZip = $true
    & cargo build --release --bin ue_asset_atlas_setup --manifest-path $CargoToml
    if ($LASTEXITCODE -ne 0) { throw "Atlas setup installer build failed." }
    $SetupExeSrc = Join-Path $TargetDir 'ue_asset_atlas_setup.exe'
    if (-not (Test-Path -LiteralPath $SetupExeSrc)) {
        throw "Expected ue_asset_atlas_setup.exe was not produced."
    }
    $SetupOut = Join-Path $OutputDirectory "UE-Asset-Atlas-Setup-$Tag.exe"
    $ZipOut = Join-Path $OutputDirectory "UE-Asset-Atlas-$Tag-Windows.zip"
    Copy-Item -LiteralPath $SetupExeSrc -Destination $SetupOut
    Move-Item -LiteralPath $TempZip -Destination $ZipOut

    if (-not $SkipUpload) {
        $login = & gh api user --jq '.login'
        if ($LASTEXITCODE -ne 0 -or $login.Trim() -ne 'delight0517') {
            throw "GitHub CLI must be authenticated as delight0517 before upload."
        }
        & gh release view $Tag --repo $Repo *> $null
        if ($LASTEXITCODE -ne 0) { throw "GitHub release $Tag must exist before uploading assets." }
        $uploadFiles = @($SetupOut, $ZipOut)
        if (Test-Path -LiteralPath $SidePanelZipOut) { $uploadFiles += $SidePanelZipOut }
        & gh release upload $Tag @uploadFiles --repo $Repo
        if ($LASTEXITCODE -ne 0) { throw "GitHub release upload failed; existing assets were not overwritten." }
    }

    Write-Output "[5/5] RELEASE_FILES_READY"
    Write-Output "DIST_PATH=$OutputDirectory"
    Write-Output "APP_PATH=$AppExe"
    Write-Output "PAYLOAD_SHA256=$((Get-FileHash -LiteralPath $ZipOut -Algorithm SHA256).Hash)"
} finally {
    if ($CreatedPayloadZip -and (Test-Path -LiteralPath $PayloadZip)) { Remove-Item -LiteralPath $PayloadZip -Force -ErrorAction SilentlyContinue }
    if (Test-Path -LiteralPath $TempZip) { Remove-Item -LiteralPath $TempZip -Force -ErrorAction SilentlyContinue }
    if (Test-Path -LiteralPath $Stage) { Remove-Item -LiteralPath $Stage -Recurse -Force -ErrorAction SilentlyContinue }
}

