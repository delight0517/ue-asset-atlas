<#
.SYNOPSIS
Builds stardesk_taskbar_guard.exe (release) and packages UE-Asset-Atlas-SidePanel-Windows.zip.
#>
[CmdletBinding()]
param(
    [string]$OutputZip = '',
    [switch]$SkipBuild
)

$ErrorActionPreference = 'Stop'
$SidePanelDir = $PSScriptRoot
$RepoRoot = Split-Path -Parent (Split-Path -Parent $SidePanelDir)
if ([string]::IsNullOrWhiteSpace($OutputZip)) {
    $OutputZip = Join-Path $RepoRoot 'website\dist\downloads\UE-Asset-Atlas-SidePanel-Windows.zip'
}
$OutputZip = [IO.Path]::GetFullPath($OutputZip)
$OutDir = Split-Path -Parent $OutputZip
if ($OutDir) { New-Item -ItemType Directory -Force -Path $OutDir | Out-Null }

$CargoToml = Join-Path $SidePanelDir 'stardesk_taskbar_guard\Cargo.toml'
$TargetDir = if ($env:CARGO_TARGET_DIR) {
    Join-Path $env:CARGO_TARGET_DIR 'release'
} else {
    Join-Path $SidePanelDir 'stardesk_taskbar_guard\target\release'
}
$BuiltExe = Join-Path $TargetDir 'stardesk_taskbar_guard.exe'
$BundledExe = Join-Path $SidePanelDir 'stardesk_taskbar_guard.exe'

if (-not $SkipBuild) {
    if (Test-Path -LiteralPath $CargoToml) {
        $cargoCmd = Get-Command cargo -ErrorAction SilentlyContinue
        if ($cargoCmd) {
            & $cargoCmd.Source build --release --manifest-path $CargoToml
            if ($LASTEXITCODE -ne 0) { throw "stardesk_taskbar_guard release build failed." }
        }
    }
}

$SourceExe = if (Test-Path -LiteralPath $BuiltExe) {
    $BuiltExe
} elseif (Test-Path -LiteralPath $BundledExe) {
    $BundledExe
} else {
    throw "stardesk_taskbar_guard.exe not found (checked $BuiltExe and $BundledExe)."
}

$Stage = Join-Path $env:TEMP ("ue_atlas_sidepanel_" + [Guid]::NewGuid().ToString('N'))
$TempZip = Join-Path $env:TEMP ("UE-Asset-Atlas-SidePanel-" + [Guid]::NewGuid().ToString('N') + '.zip')

try {
    New-Item -ItemType Directory -Force -Path $Stage | Out-Null
    Copy-Item -LiteralPath $SourceExe -Destination (Join-Path $Stage 'stardesk_taskbar_guard.exe') -Force

    foreach ($file in 'README.md', 'Install-SidePanel.ps1', 'Install-SidePanel.bat', 'Uninstall-SidePanel.ps1', 'Uninstall-SidePanel.bat') {
        $src = Join-Path $SidePanelDir $file
        if (Test-Path -LiteralPath $src) {
            Copy-Item -LiteralPath $src -Destination (Join-Path $Stage $file) -Force
        }
    }

    $McpSrc = Join-Path $SidePanelDir 'yasb-focus-mcp'
    $McpDst = Join-Path $Stage 'yasb-focus-mcp'
    if (Test-Path -LiteralPath $McpSrc) {
        New-Item -ItemType Directory -Force -Path $McpDst | Out-Null
        Copy-Item -Path (Join-Path $McpSrc '*') -Destination $McpDst -Recurse -Force -ErrorAction SilentlyContinue
    }

    $SrcRoot = Join-Path $SidePanelDir 'stardesk_taskbar_guard'
    $SrcDst = Join-Path $Stage 'stardesk_taskbar_guard_src'
    if (Test-Path -LiteralPath $SrcRoot) {
        New-Item -ItemType Directory -Force -Path (Join-Path $SrcDst 'src') | Out-Null
        foreach ($sf in 'Cargo.toml', 'Cargo.lock', 'README.md') {
            $sp = Join-Path $SrcRoot $sf
            if (Test-Path -LiteralPath $sp) {
                Copy-Item -LiteralPath $sp -Destination (Join-Path $SrcDst $sf) -Force
            }
        }
        $mainRs = Join-Path $SrcRoot 'src\main.rs'
        if (Test-Path -LiteralPath $mainRs) {
            Copy-Item -LiteralPath $mainRs -Destination (Join-Path $SrcDst 'src\main.rs') -Force
        }
    }

    Get-ChildItem -Path $Stage -Recurse -Directory -Filter '__pycache__' -ErrorAction SilentlyContinue | Remove-Item -Recurse -Force -ErrorAction SilentlyContinue
    Get-ChildItem -Path $Stage -Recurse -File -Filter '*.pyc' -ErrorAction SilentlyContinue | Remove-Item -Force -ErrorAction SilentlyContinue

    Add-Type -AssemblyName System.IO.Compression.FileSystem
    [System.IO.Compression.ZipFile]::CreateFromDirectory($Stage, $TempZip, [System.IO.Compression.CompressionLevel]::Optimal, $false)
    Move-Item -LiteralPath $TempZip -Destination $OutputZip -Force

    $hash = (Get-FileHash -LiteralPath $OutputZip -Algorithm SHA256).Hash
    [PSCustomObject]@{
        ok = $true
        zip_path = $OutputZip
        exe_source = $SourceExe
        size_bytes = (Get-Item -LiteralPath $OutputZip).Length
        sha256 = $hash
    } | ConvertTo-Json -Compress
} finally {
    if (Test-Path -LiteralPath $TempZip) { Remove-Item -LiteralPath $TempZip -Force -ErrorAction SilentlyContinue }
    if (Test-Path -LiteralPath $Stage) { Remove-Item -LiteralPath $Stage -Recurse -Force -ErrorAction SilentlyContinue }
}
