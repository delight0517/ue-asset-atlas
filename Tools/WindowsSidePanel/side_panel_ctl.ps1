<#
.SYNOPSIS
Control bridge for UE Asset Atlas Windows Side Panel & YASB Focus Bar / MCP endpoints.
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [ValidateSet('status', 'install', 'configure', 'uninstall', 'build_zip')]
    [string]$Action,
    [ValidateSet('', 'always_visible', 'dock_autohide', 'stardesk_guard')]
    [string]$Mode = '',
    [ValidateSet('', 'true', 'false')]
    [string]$SideAutoHide = '',
    [ValidateSet('', 'left', 'right', 'top', 'bottom')]
    [string]$Edge = '',
    [ValidateSet('', 'true', 'false')]
    [string]$TaskbarAutoHide = '',
    [ValidateSet('', 'install', 'start', 'stop', 'reload', 'enable-autostart', 'disable-autostart')]
    [string]$YasbAction = '',
    [ValidateSet('', 'start', 'stop', 'restart')]
    [string]$DaemonAction = '',
    [switch]$InstallYasb,
    [switch]$StartYasb,
    [switch]$StartDaemon
)

$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8

$SidePanelDir = $PSScriptRoot
$RepoRoot = Split-Path -Parent (Split-Path -Parent $SidePanelDir)
$GuardExeInstalled = Join-Path $env:LOCALAPPDATA 'Programs\StarDeskTaskbarGuard\stardesk_taskbar_guard.exe'
$PolicyPath = Join-Path $env:LOCALAPPDATA 'StarDeskTaskbarGuard\policy.json'
$McpInstalledDir = Join-Path $env:LOCALAPPDATA 'UEAssetAtlas\SidePanel\yasb-focus-mcp'
$McpBundledServer = Join-Path $SidePanelDir 'yasb-focus-mcp\server.py'
$McpInstalledServer = Join-Path $McpInstalledDir 'server.py'
$BundleZipPath = Join-Path $RepoRoot 'website\dist\downloads\UE-Asset-Atlas-SidePanel-Windows.zip'

function Resolve-YasbBinary([string]$FileName) {
    $cands = @(
        (Join-Path $env:ProgramFiles "YASB\$FileName"),
        (Join-Path $env:LOCALAPPDATA "Programs\YASB\$FileName")
    )
    foreach ($c in $cands) {
        if ($c -and (Test-Path -LiteralPath $c)) { return $c }
    }
    return ''
}

function Invoke-McpHelper([string]$PyExpr) {
    $serverDir = if (Test-Path -LiteralPath $McpInstalledServer) { $McpInstalledDir } else { Join-Path $SidePanelDir 'yasb-focus-mcp' }
    $pyCmd = Get-Command python -ErrorAction SilentlyContinue
    if (-not $pyCmd) { throw "Python 3 runtime was not found." }
    $env:PYTHONPATH = $serverDir
    $out = & $pyCmd.Source -c $PyExpr 2>&1
    $code = $LASTEXITCODE
    $text = ($out | Out-String).Trim()
    if ($code -ne 0 -and -not $text.StartsWith('{')) {
        throw "MCP helper failed: $text"
    }
    try { return ($text | ConvertFrom-Json) } catch { return $text }
}

function Get-SidePanelStatus {
    $guardInstalled = Test-Path -LiteralPath $GuardExeInstalled
    $guardProc = Get-Process 'stardesk_taskbar_guard' -ErrorAction SilentlyContinue | Select-Object -First 1
    $yasbExe = Resolve-YasbBinary 'yasb.exe'
    $yasbInstalled = -not [string]::IsNullOrWhiteSpace($yasbExe)
    $yasbProc = Get-Process 'yasb' -ErrorAction SilentlyContinue | Select-Object -First 1
    $mcpInstalled = Test-Path -LiteralPath $McpInstalledServer
    $mcpPath = if ($mcpInstalled) { $McpInstalledServer } else { $McpBundledServer }

    $modeVal = 'always_visible'
    $sideVal = $false
    if (Test-Path -LiteralPath $PolicyPath) {
        try {
            $pol = Get-Content -LiteralPath $PolicyPath -Raw | ConvertFrom-Json
            if ($pol.mode -in @('stardesk_guard', 'always_visible', 'dock_autohide')) { $modeVal = [string]$pol.mode }
            if ($null -ne $pol.sideAutoHide) { $sideVal = [bool]$pol.sideAutoHide }
        } catch {}
    }

    $regAutohide = $null
    $edgeVal = 'bottom'
    $b8 = $null
    $b12 = $null
    try {
        $v = (Get-ItemProperty -Path 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Explorer\StuckRects3' -Name Settings -ErrorAction SilentlyContinue).Settings
        if ($v -and $v.Length -ge 9) {
            $b8 = [int]$v[8]
            $regAutohide = (($b8 -band 1) -ne 0)
        }
        if ($v -and $v.Length -ge 13) {
            $b12 = [int]$v[12]
            $edgeVal = switch ($b12) { 0 { 'left' } 1 { 'top' } 2 { 'right' } 3 { 'bottom' } default { 'bottom' } }
        }
    } catch {}

    $guardStatus = $null
    if ($guardInstalled) {
        try {
            $raw = (& $GuardExeInstalled --status 2>$null | Out-String).Trim()
            if ($raw.StartsWith('{')) { $guardStatus = $raw | ConvertFrom-Json }
        } catch {}
    }

    $zipReady = Test-Path -LiteralPath $BundleZipPath
    $zipBytes = if ($zipReady) { (Get-Item -LiteralPath $BundleZipPath).Length } else { 0 }

    $escapedMcpPath = $mcpPath.Replace('\', '\\').Replace('"', '\"')
    $mcpSnippet = "{`n  `"mcpServers`": {`n    `"yasb-focus-mcp`": {`n      `"command`": `"python`",`n      `"args`": [`n        `"$escapedMcpPath`"`n      ]`n    }`n  }`n}"

    return [ordered]@{
        ok = $true
        guard_installed = $guardInstalled
        guard_exe = $GuardExeInstalled
        guard_running = [bool]($guardProc -or ($guardStatus -and $guardStatus.daemonRunning))
        mode = if ($guardStatus -and $guardStatus.mode) { [string]$guardStatus.mode } else { $modeVal }
        side_autohide = if ($guardStatus -and $null -ne $guardStatus.sideAutoHide) { [bool]$guardStatus.sideAutoHide } else { $sideVal }
        edge = if ($guardStatus -and $guardStatus.edge) { [string]$guardStatus.edge } else { $edgeVal }
        registry_autohide = $regAutohide
        taskbar_raw_state = if ($guardStatus) { $guardStatus.taskbarRawState } else { $null }
        settings_byte8 = $b8
        settings_byte12 = $b12
        yasb_installed = $yasbInstalled
        yasb_running = [bool]$yasbProc
        yasb_exe = $yasbExe
        mcp_installed = $mcpInstalled
        mcp_server_py = $mcpPath
        mcp_snippet = $mcpSnippet
        bundle_ready = $zipReady
        bundle_size_bytes = $zipBytes
        stardesk_session_active = if ($guardStatus) { [bool]$guardStatus.starDeskSessionActive } else { $false }
    }
}

try {
    if ($Action -eq 'status') {
        Get-SidePanelStatus | ConvertTo-Json -Depth 6 -Compress
        exit 0
    }

    if ($Action -eq 'build_zip') {
        $builder = Join-Path $SidePanelDir 'build_side_panel_bundle.ps1'
        $out = & $builder -OutputZip $BundleZipPath
        Write-Output ($out | Out-String).Trim()
        exit 0
    }

    if ($Action -eq 'install') {
        $installer = Join-Path $SidePanelDir 'Install-SidePanel.ps1'
        $params = @{ Json = $true }
        if ($Mode) { $params['Mode'] = $Mode }
        if ($SideAutoHide) { $params['SideAutoHide'] = $SideAutoHide }
        if ($Edge) { $params['Edge'] = $Edge }
        if ($InstallYasb) { $params['InstallYasb'] = $true }
        if ($StartYasb) { $params['StartYasb'] = $true }
        if ($StartDaemon) { $params['StartDaemon'] = $true }
        $out = & $installer @params
        $text = ($out | Out-String).Trim()
        $status = Get-SidePanelStatus
        $res = [ordered]@{ ok = $true; message = 'Windows Side Panel & YASB Focus MCP installed.'; install = $(try { $text | ConvertFrom-Json } catch { $text }); status = $status }
        $res | ConvertTo-Json -Depth 7 -Compress
        exit 0
    }

    if ($Action -eq 'uninstall') {
        $uninst = Join-Path $SidePanelDir 'Uninstall-SidePanel.ps1'
        $null = & $uninst -KeepPolicy -Json
        $status = Get-SidePanelStatus
        [ordered]@{ ok = $true; message = 'Windows Side Panel removed (policy.json preserved).'; status = $status } | ConvertTo-Json -Depth 6 -Compress
        exit 0
    }

    if ($Action -eq 'configure') {
        $ops = @()

        if ($DaemonAction -eq 'stop') {
            if (Test-Path -LiteralPath $GuardExeInstalled) {
                & $GuardExeInstalled --stop-daemon *> $null
                Start-Sleep -Milliseconds 300
            }
            Get-Process 'stardesk_taskbar_guard' -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue
            $ops += 'daemon:stopped'
        }

        if ($Mode -or $SideAutoHide) {
            if (Test-Path -LiteralPath $GuardExeInstalled) {
                $curStatus = Get-SidePanelStatus
                $nextMode = if ($Mode) { $Mode } else { [string]$curStatus.mode }
                $argsList = @('--set-policy', $nextMode)
                if ($SideAutoHide) { $argsList += @('--side-autohide', $SideAutoHide) }
                $null = & $GuardExeInstalled @argsList 2>&1
                $ops += "policy:${nextMode}"
            } else {
                $mArg = if ($Mode) { "'$Mode'" } else { 'None' }
                $sArg = if ($SideAutoHide -eq 'true') { 'True' } elseif ($SideAutoHide -eq 'false') { 'False' } else { 'None' }
                $null = Invoke-McpHelper "import json, server; print(json.dumps(server.set_side_panel_policy(mode=$mArg, side_autohide=$sArg)))"
                $ops += 'policy:updated'
            }
        }

        if ($TaskbarAutoHide) {
            $pyBool = if ($TaskbarAutoHide -eq 'true') { 'True' } else { 'False' }
            $null = Invoke-McpHelper "import json, server; print(json.dumps(server.set_taskbar_autohide($pyBool)))"
            $ops += "autohide:${TaskbarAutoHide}"
        }

        if ($Edge) {
            $null = Invoke-McpHelper "import json, server; print(json.dumps(server.set_taskbar_position('$Edge')))"
            $ops += "edge:${Edge}"
        }

        if ($YasbAction) {
            if ($YasbAction -eq 'install') {
                $null = Invoke-McpHelper "import json, server; print(json.dumps(server.install_yasb()))"
            } else {
                $null = Invoke-McpHelper "import json, server; print(json.dumps(server.control_yasb('$YasbAction')))"
            }
            $ops += "yasb:${YasbAction}"
        }

        if ($DaemonAction -in @('start', 'restart')) {
            if ($DaemonAction -eq 'restart' -and (Test-Path -LiteralPath $GuardExeInstalled)) {
                & $GuardExeInstalled --stop-daemon *> $null
                Start-Sleep -Milliseconds 250
                Get-Process 'stardesk_taskbar_guard' -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue
                Start-Sleep -Milliseconds 150
            }
            if (Test-Path -LiteralPath $GuardExeInstalled) {
                Start-Process -FilePath $GuardExeInstalled -ArgumentList '--daemon' -WindowStyle Hidden
                Start-Sleep -Milliseconds 300
                $ops += "daemon:${DaemonAction}"
            }
        }

        $status = Get-SidePanelStatus
        [ordered]@{
            ok = $true
            message = if ($ops.Count -gt 0) { "Applied (" + ($ops -join ', ') + ")" } else { 'No changes requested' }
            status = $status
        } | ConvertTo-Json -Depth 6 -Compress
        exit 0
    }
} catch {
    [ordered]@{ ok = $false; message = $_.Exception.Message } | ConvertTo-Json -Compress
    exit 0
}
