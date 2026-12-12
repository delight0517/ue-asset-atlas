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
$Stage = Join-Path $env:TEMP ("ue_atlas_rel_" + [Guid]::NewGuid().ToString('N'))
$TempZip = Join-Path $env:TEMP ("UE-Asset-Atlas-" + [Guid]::NewGuid().ToString('N') + '.zip')
if ([string]::IsNullOrWhiteSpace($OutputDirectory)) {
    $OutputDirectory = Join-Path $env:TEMP ("ue_atlas_dist_" + [Guid]::NewGuid().ToString('N'))
}
$OutputDirectory = [IO.Path]::GetFullPath($OutputDirectory)

New-Item -ItemType Directory -Force -Path $Stage, $OutputDirectory | Out-Null

try {
    Write-Output "[1/4] Building Atlas app and installer..."
    & cargo build --release --bin ue_asset_atlas --bin ue_asset_atlas_setup --manifest-path $CargoToml
    if ($LASTEXITCODE -ne 0) { throw "Atlas release build failed." }

    $AppExe = Join-Path $TargetDir 'ue_asset_atlas.exe'
    $SetupExeSrc = Join-Path $TargetDir 'ue_asset_atlas_setup.exe'
    if (-not (Test-Path -LiteralPath $AppExe) -or -not (Test-Path -LiteralPath $SetupExeSrc)) {
        throw "Expected release binaries were not produced."
    }
    Copy-Item -LiteralPath $AppExe -Destination (Join-Path $Stage 'ue_asset_atlas.exe')

    Write-Output "[2/4] Staging application payload..."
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
    Get-ChildItem -Path $Stage -Recurse -Directory -Filter '__pycache__' -ErrorAction SilentlyContinue | Remove-Item -Recurse -Force -ErrorAction SilentlyContinue
    Get-ChildItem -Path $Stage -Recurse -File -Filter '*.pyc' -ErrorAction SilentlyContinue | Remove-Item -Force -ErrorAction SilentlyContinue
    [System.IO.Compression.ZipFile]::CreateFromDirectory($Stage, $TempZip, [System.IO.Compression.CompressionLevel]::Optimal, $false)

    Write-Output "[3/4] Preparing versioned release files..."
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
        & gh release upload $Tag $SetupOut $ZipOut --repo $Repo
        if ($LASTEXITCODE -ne 0) { throw "GitHub release upload failed; existing assets were not overwritten." }
    }

    Write-Output "[4/4] RELEASE_FILES_READY"
    Write-Output "DIST_PATH=$OutputDirectory"
    Write-Output "APP_PATH=$AppExe"
    Write-Output "PAYLOAD_SHA256=$((Get-FileHash -LiteralPath $ZipOut -Algorithm SHA256).Hash)"
} finally {
    if (Test-Path -LiteralPath $TempZip) { Remove-Item -LiteralPath $TempZip -Force -ErrorAction SilentlyContinue }
    if (Test-Path -LiteralPath $Stage) { Remove-Item -LiteralPath $Stage -Recurse -Force -ErrorAction SilentlyContinue }
}

