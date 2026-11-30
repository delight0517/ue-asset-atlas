<#
.SYNOPSIS
Zero-token one-click builder & GitHub Release uploader for UE Asset Atlas Installer.
Usage: powershell -NoProfile -ExecutionPolicy Bypass -File Tools\release_installer.ps1
#>
[CmdletBinding()]
param(
    [string]$Tag = "v1.0.0",
    [string]$Repo = "delight0517/ue-asset-atlas",
    [int]$MinIntervalHours = 6,
    [switch]$Force,
    [switch]$SkipUpload
)

$ErrorActionPreference = 'Stop'
$RepoRoot = Split-Path -Parent $PSScriptRoot
$RustDir = Join-Path $RepoRoot 'RustApp'
$CargoToml = Join-Path $RustDir 'Cargo.toml'
$TargetDir = if ($env:CARGO_TARGET_DIR) { Join-Path $env:CARGO_TARGET_DIR 'release' } else { Join-Path $RustDir 'target\release' }

Write-Output "[1/5] Stopping running ue_asset_atlas..."
Get-Process 'ue_asset_atlas' -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue
Start-Sleep -Milliseconds 300

Write-Output "[2/5] Building ue_asset_atlas.exe..."
& cargo build --release --bin ue_asset_atlas --manifest-path $CargoToml
if ($LASTEXITCODE -ne 0) { throw "cargo build ue_asset_atlas failed" }
$MainExe = Join-Path $TargetDir 'ue_asset_atlas.exe'
Copy-Item -Force $MainExe (Join-Path $RepoRoot 'ue_asset_atlas.exe')

Write-Output "[3/5] Packaging payload.zip..."
$PayloadZip = Join-Path $RustDir 'payload.zip'
if (Test-Path $PayloadZip) { Remove-Item -Force $PayloadZip }
Add-Type -AssemblyName System.IO.Compression
Add-Type -AssemblyName System.IO.Compression.FileSystem

$Stage = Join-Path $env:TEMP ("ue_atlas_rel_" + [Guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Force -Path $Stage | Out-Null

try {
    foreach ($f in 'ue_asset_atlas.exe', 'ue_asset_atlas.ico', 'Install-UE-Asset-Atlas.bat', 'Uninstall-UE-Asset-Atlas.bat', 'BlackLionAssetArchive.uplugin', 'README.md', 'LICENSE') {
        $src = Join-Path $RepoRoot $f
        if (Test-Path $src) { Copy-Item -Force $src (Join-Path $Stage $f) }
    }
    foreach ($d in 'website', 'Integrations', 'Tools', 'Installer', 'Source', 'Config') {
        $src = Join-Path $RepoRoot $d
        if (Test-Path $src) {
            $dst = Join-Path $Stage $d
            New-Item -ItemType Directory -Force -Path $dst | Out-Null
            Copy-Item -Recurse -Force "$src\*" $dst -ErrorAction SilentlyContinue
        }
    }
    Get-ChildItem -Path $Stage -Recurse -Directory -Filter '__pycache__' -ErrorAction SilentlyContinue | Remove-Item -Recurse -Force -ErrorAction SilentlyContinue
    Get-ChildItem -Path $Stage -Recurse -File -Filter '*.pyc' -ErrorAction SilentlyContinue | Remove-Item -Force -ErrorAction SilentlyContinue

    [System.IO.Compression.ZipFile]::CreateFromDirectory($Stage, $PayloadZip, [System.IO.Compression.CompressionLevel]::Optimal, $false)

    Write-Output "[4/5] Building ue_asset_atlas_setup.exe..."
    & cargo build --release --bin ue_asset_atlas_setup --manifest-path $CargoToml
    if ($LASTEXITCODE -ne 0) { throw "cargo build ue_asset_atlas_setup failed" }

    $SetupExeSrc = Join-Path $TargetDir 'ue_asset_atlas_setup.exe'
    $OutDir = Join-Path $env:TEMP ("ue_atlas_dist_" + [Guid]::NewGuid().ToString('N'))
    New-Item -ItemType Directory -Force -Path $OutDir | Out-Null
    $SetupOut = Join-Path $OutDir "UE-Asset-Atlas-Setup-$Tag.exe"
    $ZipOut = Join-Path $OutDir "UE-Asset-Atlas-$Tag-Windows.zip"
    Copy-Item -Force $SetupExeSrc $SetupOut
    Move-Item -Force $PayloadZip $ZipOut

    if (-not $SkipUpload) {
        $StateFile = Join-Path $env:LOCALAPPDATA 'UEAssetAtlas\last_release_state.json'
        $PayloadHash = (Get-FileHash -Path $ZipOut -Algorithm SHA256).Hash
        $ShouldUpload = $true
        if (-not $Force -and (Test-Path $StateFile)) {
            try {
                $prev = Get-Content -Path $StateFile -Raw | ConvertFrom-Json
                if ($prev.hash -eq $PayloadHash -and $prev.tag -eq $Tag) {
                    Write-Output "[5/5] SKIPPED_NO_CHANGES (payload SHA-256 unchanged; zero network used)"
                    $ShouldUpload = $false
                } elseif ($prev.uploaded_at) {
                    $elapsedHours = ((Get-Date) - [DateTime]::Parse($prev.uploaded_at)).TotalHours
                    if ($elapsedHours -lt $MinIntervalHours) {
                        Write-Output ("[5/5] SKIPPED_COOLDOWN_TERM ({0:N1}h < {1}h; use -Force to override)" -f $elapsedHours, $MinIntervalHours)
                        $ShouldUpload = $false
                    }
                }
            } catch { }
        }
        if ($ShouldUpload) {
            Write-Output "[5/5] Uploading to GitHub Release $Tag ($Repo)..."
            & gh release upload $Tag $SetupOut $ZipOut --clobber --repo $Repo
            if ($LASTEXITCODE -ne 0) { throw "gh release upload failed" }
            $StateDir = Split-Path -Parent $StateFile
            New-Item -ItemType Directory -Force -Path $StateDir | Out-Null
            @{ hash = $PayloadHash; tag = $Tag; uploaded_at = (Get-Date).ToString('o') } | ConvertTo-Json -Compress | Set-Content -Path $StateFile -Encoding UTF8
            & gh release view $Tag --repo $Repo --json tagName,assets --jq '{tag: .tagName, assets: [.assets[] | {name, size, updatedAt}]}'
        }
    } else {
        Write-Output "SKIP_UPLOAD: $SetupOut | $ZipOut"
    }

    Remove-Item -Recurse -Force $OutDir -ErrorAction SilentlyContinue
} finally {
    if (Test-Path $PayloadZip) { Remove-Item -Force $PayloadZip -ErrorAction SilentlyContinue }
    Remove-Item -Recurse -Force $Stage -ErrorAction SilentlyContinue
}

Write-Output "RELEASE_INSTALLER_DONE"
