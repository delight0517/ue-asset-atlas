<#
 Atlas AI Hub component manager. Pick only what you want.
   atlas_aihub.ps1 list
   atlas_aihub.ps1 install bbs [presentation-hub ...]
   atlas_aihub.ps1 remove  bbs
 State: %LocalAppData%\UEAssetAtlas\AIHub\installed.json ; shims: ...\AIHub\bin\<command>.cmd
 Install never edits user/global settings and never copies component code.
#>
param(
    [Parameter(Position=0)][ValidateSet('list','install','remove','status')][string]$Action = 'list',
    [Parameter(Position=1, ValueFromRemainingArguments=$true)][string[]]$Ids
)
$ErrorActionPreference = 'Stop'
$AtlasRoot = Split-Path -Parent $PSScriptRoot
$Registry  = Join-Path $AtlasRoot 'AIHub\components.json'
$HubHome   = Join-Path $env:LOCALAPPDATA 'UEAssetAtlas\AIHub'
$BinDir    = Join-Path $HubHome 'bin'
$StateFile = Join-Path $HubHome 'installed.json'
$reg = Get-Content -Raw -Encoding UTF8 $Registry | ConvertFrom-Json

function Get-State { if (Test-Path $StateFile) { @((Get-Content -Raw $StateFile | ConvertFrom-Json).installed) } else { @() } }
function Set-State($list) { New-Item -ItemType Directory -Force $HubHome | Out-Null; (@{ installed = @($list) } | ConvertTo-Json) | Set-Content -Encoding UTF8 $StateFile }
function Resolve-Root($c) {
    $sr = $c.sourceRoot
    if ($sr.env) { $v = [Environment]::GetEnvironmentVariable($sr.env); if ($v) { return $v } }
    return [IO.Path]::GetFullPath((Join-Path $AtlasRoot $sr.relative))
}
function Find-Comp($id) { $c = $reg.components | Where-Object id -eq $id; if (-not $c) { throw "Unknown component '$id'. Run: list" }; $c }

function Install-Comp($c) {
    $root = Resolve-Root $c
    foreach ($r in $c.requires) { if (-not (Test-Path (Join-Path $root $r))) { throw "[$($c.id)] missing '$r' under $root (set env var ATLAS_BBS_ROOT if elsewhere)" } }
    New-Item -ItemType Directory -Force $BinDir | Out-Null
    foreach ($p in $c.commands.PSObject.Properties) {
        $target = Join-Path $root $p.Value
        "@echo off`r`n$($c.runtime) `"$target`" %*" | Set-Content -Encoding ASCII (Join-Path $BinDir "$($p.Name).cmd")
    }
    Set-State (@(Get-State | Where-Object { $_ -ne $c.id }) + $c.id)
    Write-Host "installed: $($c.id) -> $BinDir"
}
function Remove-Comp($c) {
    if ($c.onRemove) {  # optional hook: component undoes its own system changes (it asks y/N itself)
        $first = @($c.commands.PSObject.Properties)[0].Value
        $script = Join-Path (Resolve-Root $c) $first
        if (Test-Path $script) { & powershell -NoProfile -ExecutionPolicy Bypass -File $script $c.onRemove }
    }
    foreach ($p in $c.commands.PSObject.Properties) { Remove-Item -Force -ErrorAction SilentlyContinue (Join-Path $BinDir "$($p.Name).cmd") }
    Set-State @(Get-State | Where-Object { $_ -ne $c.id })
    Write-Host "removed: $($c.id) (source untouched)"
}

switch ($Action) {
    { $_ -in 'list','status' } {
        $st = Get-State
        foreach ($c in $reg.components) {
            $ok = $true; $root = Resolve-Root $c
            foreach ($r in $c.requires) { if (-not (Test-Path (Join-Path $root $r))) { $ok = $false } }
            '{0,-18} {1,-10} {2,-9} {3}' -f $c.id, $(if ($st -contains $c.id) {'INSTALLED'} else {'-'}), $(if ($ok) {'available'} else {'no-source'}), $c.desc
        }
    }
    'install' { if (-not $Ids) { throw 'Name at least one component id (nothing is installed by default).' }; foreach ($i in $Ids) { Install-Comp (Find-Comp $i) } }
    'remove'  { if (-not $Ids) { throw 'Name at least one component id.' }; foreach ($i in $Ids) { Remove-Comp (Find-Comp $i) } }
}
