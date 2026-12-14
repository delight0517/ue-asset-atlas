<#
.SYNOPSIS
Installs the UE Asset Atlas Windows Side Panel toolkit (stardesk_taskbar_guard + yasb-focus-mcp).
#>
[CmdletBinding()]
param(
    [ValidateSet('keep', 'always_visible', 'dock_autohide', 'stardesk_guard')]
    [string]$Mode = 'keep',
    [ValidateSet('keep', 'true', 'false')]
    [string]$SideAutoHide = 'keep',
    [ValidateSet('keep', 'left', 'right', 'top', 'bottom')]
    [string]$Edge = 'keep',
    [switch]$InstallYasb,
    [switch]$StartYasb,
    [switch]$StartDaemon,
    [switch]$Json
)

$ErrorActionPreference = 'Stop'
$BundleRoot = $PSScriptRoot
$GuardInstallDir = Join-Path $env:LOCALAPPDATA 'Programs\StarDeskTaskbarGuard'
$GuardExeDst = Join-Path $GuardInstallDir 'stardesk_taskbar_guard.exe'
$PolicyDir = Join-Path $env:LOCALAPPDATA 'StarDeskTaskbarGuard'
$PolicyPath = Join-Path $PolicyDir 'policy.json'
$McpInstallDir = Join-Path $env:LOCALAPPDATA 'UEAssetAtlas\SidePanel\yasb-focus-mcp'

function Resolve-GuardExe {
    $candidates = @(
        (Join-Path $BundleRoot 'stardesk_taskbar_guard.exe'),
        $(if ($env:CARGO_TARGET_DIR) { Join-Path $env:CARGO_TARGET_DIR 'release\stardesk_taskbar_guard.exe' } else { '' }),
        (Join-Path $BundleRoot 'stardesk_taskbar_guard\target\release\stardesk_taskbar_guard.exe')
    )
    foreach ($c in $candidates) {
        if ($c -and (Test-Path -LiteralPath $c)) { return $c }
    }
    foreach ($srcDirName in 'stardesk_taskbar_guard', 'stardesk_taskbar_guard_src') {
        $toml = Join-Path $BundleRoot "$srcDirName\Cargo.toml"
        if (Test-Path -LiteralPath $toml) {
            $cargo = Get-Command cargo -ErrorAction SilentlyContinue
            if ($cargo) {
                & $cargo.Source build --release --manifest-path $toml
                if ($LASTEXITCODE -eq 0) {
                    $built = if ($env:CARGO_TARGET_DIR) {
                        Join-Path $env:CARGO_TARGET_DIR 'release\stardesk_taskbar_guard.exe'
                    } else {
                        Join-Path $BundleRoot "$srcDirName\target\release\stardesk_taskbar_guard.exe"
                    }
                    if (Test-Path -LiteralPath $built) { return $built }
                }
            }
        }
    }
    throw "stardesk_taskbar_guard.exe not found and Cargo source build was unavailable."
}

$GuardExeSrc = Resolve-GuardExe

if (Test-Path -LiteralPath $GuardExeDst) {
    try { & $GuardExeDst --stop-daemon *> $null } catch {}
    Start-Sleep -Milliseconds 300
}
Get-Process 'stardesk_taskbar_guard' -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue
Start-Sleep -Milliseconds 250

New-Item -ItemType Directory -Force -Path $GuardInstallDir, $PolicyDir, $McpInstallDir | Out-Null
Copy-Item -LiteralPath $GuardExeSrc -Destination $GuardExeDst -Force

$McpSrc = Join-Path $BundleRoot 'yasb-focus-mcp'
if (Test-Path -LiteralPath $McpSrc) {
    Copy-Item -Path (Join-Path $McpSrc '*') -Destination $McpInstallDir -Recurse -Force -ErrorAction SilentlyContinue
}
$ServerPyPath = Join-Path $McpInstallDir 'server.py'
$McpSnippetPath = Join-Path $McpInstallDir 'mcp-config.ready.json'
$mcpSnippetObj = [ordered]@{
    mcpServers = [ordered]@{
        'yasb-focus-mcp' = [ordered]@{
            command = 'python'
            args = @($ServerPyPath)
        }
    }
}
$mcpSnippetObj | ConvertTo-Json -Depth 5 | Set-Content -LiteralPath $McpSnippetPath -Encoding UTF8

# Preserve existing policy.json or initialize a non-intrusive default for new Atlas users
$curMode = 'always_visible'
$curSide = $false
$curSkip = $true
if (Test-Path -LiteralPath $PolicyPath) {
    try {
        $existing = Get-Content -LiteralPath $PolicyPath -Raw | ConvertFrom-Json
        if ($existing.mode -in @('stardesk_guard', 'always_visible', 'dock_autohide')) { $curMode = [string]$existing.mode }
        if ($null -ne $existing.sideAutoHide) { $curSide = [bool]$existing.sideAutoHide }
        if ($null -ne $existing.starDeskSkipAiLimit) { $curSkip = [bool]$existing.starDeskSkipAiLimit }
    } catch {}
}
if ($Mode -ne 'keep') { $curMode = $Mode }
if ($SideAutoHide -ne 'keep') { $curSide = ($SideAutoHide -eq 'true') }

$policyObj = [ordered]@{
    mode = $curMode
    starDeskSkipAiLimit = $curSkip
    sideAutoHide = $curSide
}
$policyTmp = "$PolicyPath.tmp"
$policyObj | ConvertTo-Json -Depth 3 | Set-Content -LiteralPath $policyTmp -Encoding UTF8
Move-Item -LiteralPath $policyTmp -Destination $PolicyPath -Force

$yasbResult = $null
if ($InstallYasb -and (Test-Path -LiteralPath $ServerPyPath)) {
    $pyCmd = Get-Command python -ErrorAction SilentlyContinue
    if ($pyCmd) {
        $yasbOut = & $pyCmd.Source -c "import json, sys; sys.path.insert(0, r'$McpInstallDir'); import server; print(json.dumps(server.install_yasb()))" 2>&1
        try { $yasbResult = ($yasbOut | Out-String).Trim() | ConvertFrom-Json } catch { $yasbResult = ($yasbOut | Out-String).Trim() }
    }
}

$edgeResult = $null
if ($Edge -ne 'keep' -and (Test-Path -LiteralPath $ServerPyPath)) {
    $pyCmd = Get-Command python -ErrorAction SilentlyContinue
    if ($pyCmd) {
        $edgeOut = & $pyCmd.Source -c "import json, sys; sys.path.insert(0, r'$McpInstallDir'); import server; print(json.dumps(server.set_taskbar_position('$Edge')))" 2>&1
        try { $edgeResult = ($edgeOut | Out-String).Trim() | ConvertFrom-Json } catch { $edgeResult = ($edgeOut | Out-String).Trim() }
    }
}

if ($StartDaemon) {
    Start-Process -FilePath $GuardExeDst -ArgumentList '--daemon' -WindowStyle Hidden
    Start-Sleep -Milliseconds 350
}

$yasbStartResult = $null
if ($StartYasb -and (Test-Path -LiteralPath $ServerPyPath)) {
    $pyCmd = Get-Command python -ErrorAction SilentlyContinue
    if ($pyCmd) {
        $ysOut = & $pyCmd.Source -c "import json, sys; sys.path.insert(0, r'$McpInstallDir'); import server; print(json.dumps(server.control_yasb('start')))" 2>&1
        try { $yasbStartResult = ($ysOut | Out-String).Trim() | ConvertFrom-Json } catch { $yasbStartResult = ($ysOut | Out-String).Trim() }
    }
}

$statusRaw = & $GuardExeDst --status 2>$null
$statusObj = $null
try { $statusObj = ($statusRaw | Out-String).Trim() | ConvertFrom-Json } catch {}

$result = [ordered]@{
    ok = $true
    guard_exe = $GuardExeDst
    policy_path = $PolicyPath
    mcp_server_py = $ServerPyPath
    mcp_config_file = $McpSnippetPath
    policy = $policyObj
    yasb_install = $yasbResult
    yasb_start = $yasbStartResult
    edge_change = $edgeResult
    status = $statusObj
}

if ($Json) {
    $result | ConvertTo-Json -Depth 6 -Compress
} else {
    Write-Output "UE Asset Atlas Windows Side Panel installed successfully!"
    Write-Output "  Guard Binary : $GuardExeDst"
    Write-Output "  Policy File  : $PolicyPath"
    Write-Output "  YASB MCP     : $ServerPyPath"
    Write-Output "  MCP Snippet  : $McpSnippetPath"
}
