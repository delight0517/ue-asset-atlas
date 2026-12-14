<#
.SYNOPSIS
Cleanly stops and removes the UE Asset Atlas Windows Side Panel toolkit.
#>
[CmdletBinding()]
param(
    [switch]$KeepPolicy,
    [switch]$Json
)

$ErrorActionPreference = 'Continue'
$GuardInstallDir = Join-Path $env:LOCALAPPDATA 'Programs\StarDeskTaskbarGuard'
$GuardExeDst = Join-Path $GuardInstallDir 'stardesk_taskbar_guard.exe'
$PolicyDir = Join-Path $env:LOCALAPPDATA 'StarDeskTaskbarGuard'
$SidePanelDir = Join-Path $env:LOCALAPPDATA 'UEAssetAtlas\SidePanel'

if (Test-Path -LiteralPath $GuardExeDst) {
    try { & $GuardExeDst --set-policy always_visible --side-autohide false *> $null } catch {}
    try { & $GuardExeDst --stop-daemon *> $null } catch {}
    Start-Sleep -Milliseconds 300
}
Get-Process 'stardesk_taskbar_guard' -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue
Start-Sleep -Milliseconds 200

$RunPath = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Run'
if (Test-Path $RunPath) {
    Remove-ItemProperty -Path $RunPath -Name 'StarDeskTaskbarGuard' -ErrorAction SilentlyContinue
}

if (Test-Path -LiteralPath $GuardInstallDir) {
    Remove-Item -LiteralPath $GuardInstallDir -Recurse -Force -ErrorAction SilentlyContinue
}
if (Test-Path -LiteralPath $SidePanelDir) {
    Remove-Item -LiteralPath $SidePanelDir -Recurse -Force -ErrorAction SilentlyContinue
}
if (-not $KeepPolicy -and (Test-Path -LiteralPath $PolicyDir)) {
    Remove-Item -LiteralPath $PolicyDir -Recurse -Force -ErrorAction SilentlyContinue
}

$res = [ordered]@{ ok = $true; uninstalled = $true }
if ($Json) {
    $res | ConvertTo-Json -Compress
} else {
    Write-Output "UE_ATLAS_SIDE_PANEL_UNINSTALLED_OK"
}
