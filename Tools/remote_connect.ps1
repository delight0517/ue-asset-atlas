<#
 remote-connect: keep `claude remote-control` alive from the real claude.exe, with ANTHROPIC_BASE_URL cleared.
 Nothing system-level changes unless you run an action that prints a plan and you confirm (or pass -Yes).

   remote_connect.ps1 status                 read-only: exe, PATH, task, model/effort, wrapper warnings
   remote_connect.ps1 plan                   print exactly what apply would change
   remote_connect.ps1 apply  [-Yes]          register logon task + add .local\bin to USER PATH
   remote_connect.ps1 uninstall [-Yes]       remove the task + the PATH entry this tool added
   remote_connect.ps1 model-get | model-set [-Model sonnet] [-Effort low] [-Yes] | model-unset [-Yes]
   remote_connect.ps1 run                    foreground supervisor loop (what the task executes)
#>
param(
    [Parameter(Position=0)][ValidateSet('status','plan','apply','uninstall','model-get','model-set','model-unset','run')][string]$Action = 'status',
    [string]$WorkDir = 'C:\Users\delig\Desktop\app dev',
    [string]$ClaudeExe = (Join-Path $env:USERPROFILE '.local\bin\claude.exe'),
    [string]$RcArgs = '',
    [string]$Model = 'sonnet',
    [string]$Effort = 'low',
    [switch]$Yes
)
$ErrorActionPreference = 'Stop'
$TaskName  = 'AtlasRemoteConnect'
$BinDir    = Split-Path -Parent $ClaudeExe
$StateDir  = Join-Path $env:LOCALAPPDATA 'UEAssetAtlas\RemoteConnect'
$StateFile = Join-Path $StateDir 'state.json'
$LogFile   = Join-Path $StateDir 'remote_connect.log'
$Settings  = Join-Path $env:USERPROFILE '.claude\settings.json'
$Self      = $MyInvocation.MyCommand.Path

function Log($m) { New-Item -ItemType Directory -Force $StateDir | Out-Null
    if ((Test-Path $LogFile) -and (Get-Item $LogFile).Length -gt 1MB) { Move-Item -Force $LogFile "$LogFile.old" }
    "$((Get-Date).ToString('s')) $m" | Add-Content -Encoding UTF8 $LogFile }
function Confirm-Change($what) { if ($Yes) { return }
    $a = Read-Host "$what  -- proceed? [y/N]"; if ($a -notmatch '^(y|yes)$') { throw 'cancelled (nothing changed)' } }
function Get-State { if (Test-Path $StateFile) { Get-Content -Raw $StateFile | ConvertFrom-Json } else { [pscustomobject]@{ pathAdded = $false; modelBackup = $null } } }
function Set-State($s) { New-Item -ItemType Directory -Force $StateDir | Out-Null; $s | ConvertTo-Json -Depth 5 | Set-Content -Encoding UTF8 $StateFile }

# user PATH written raw so %VAR% entries keep REG_EXPAND_SZ
function Get-UserPath { $k = [Microsoft.Win32.Registry]::CurrentUser.OpenSubKey('Environment')
    try { [string]$k.GetValue('Path', '', 'DoNotExpandEnvironmentNames') } finally { $k.Close() } }
function Set-UserPath($v) { $k = [Microsoft.Win32.Registry]::CurrentUser.OpenSubKey('Environment', $true)
    try { $k.SetValue('Path', $v, [Microsoft.Win32.RegistryValueKind]::ExpandString) } finally { $k.Close() } }
function Has-PathEntry { ((Get-UserPath) -split ';' | ForEach-Object { $_.TrimEnd('\').ToLower() }) -contains $BinDir.TrimEnd('\').ToLower() }

function Task-Action {  # hidden launch via wscript + vbs (no console flash)
    $vbs = Join-Path $StateDir 'launch_hidden.vbs'
    New-Item -ItemType Directory -Force $StateDir | Out-Null
    $cmd = "powershell.exe -NoProfile -ExecutionPolicy Bypass -File ""$Self"" run -WorkDir ""$WorkDir"" -ClaudeExe ""$ClaudeExe"""
    if ($RcArgs) { $cmd += " -RcArgs ""$RcArgs""" }
    ('CreateObject("WScript.Shell").Run "' + $cmd.Replace('"','""') + '", 0, False') | Set-Content -Encoding ASCII $vbs
    New-ScheduledTaskAction -Execute 'wscript.exe' -Argument "`"$vbs`""
}

function Show-Plan {
    "== remote-connect plan (nothing applied yet) =="
    "1) Scheduled task '$TaskName' (current user, at logon, auto-restart): wscript -> hidden powershell -> run loop"
    "   loop: cd '$WorkDir'; clear ANTHROPIC_BASE_URL/ANTHROPIC_AUTH_TOKEN in that process; run '$ClaudeExe' remote-control $RcArgs"
    "   on exit/disconnect: wait 10s,20s,40s.. (max 5min; reset after a >2min run); log: $LogFile"
    "2) USER PATH: " + $(if (Has-PathEntry) { "'$BinDir' already present - no change" } else { "append '$BinDir' (HKCU\Environment, value type kept)" })
    "3) Not changed: machine PATH, claude.cmd wrappers, ANTHROPIC_* env vars, ~/.claude/settings.json (use model-set separately)."
}

switch ($Action) {
'status' {
    "claude.exe : $(if (Test-Path $ClaudeExe) { & $ClaudeExe --version } else { 'MISSING at ' + $ClaudeExe })"
    "user PATH  : $(if (Has-PathEntry) { 'has ' + $BinDir } else { 'MISSING ' + $BinDir })"
    $t = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
    "task       : $(if ($t) { $t.State } else { 'not registered' })"
    "BASE_URL   : user='$([Environment]::GetEnvironmentVariable('ANTHROPIC_BASE_URL','User'))' machine='$([Environment]::GetEnvironmentVariable('ANTHROPIC_BASE_URL','Machine'))' process='$env:ANTHROPIC_BASE_URL'"
    $w = Get-Command claude -All -ErrorAction SilentlyContinue | Where-Object { $_.Source -notlike '*claude.exe' }
    if ($w) { "wrappers    : WARNING shadowing claude -> " + (($w | ForEach-Object Source) -join ', ') }
    if (Test-Path $Settings) { $j = Get-Content -Raw $Settings | ConvertFrom-Json; "model/effort: $($j.model) / $($j.effortLevel)" }
    if (Test-Path $LogFile) { "last log    : " + (Get-Content $LogFile -Tail 3 -Encoding UTF8 | Out-String).Trim() }
}
'plan' { Show-Plan }
'apply' {
    Show-Plan; Confirm-Change 'Apply the above'
    if (-not (Test-Path $ClaudeExe)) { throw "claude.exe not found: $ClaudeExe" }
    $trig = New-ScheduledTaskTrigger -AtLogOn -User "$env:USERDOMAIN\$env:USERNAME"
    $set  = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1) -ExecutionTimeLimit ([TimeSpan]::Zero) -MultipleInstances IgnoreNew
    Register-ScheduledTask -TaskName $TaskName -Action (Task-Action) -Trigger $trig -Settings $set -Description 'Atlas remote-connect: claude remote-control keep-alive' -Force | Out-Null
    $s = Get-State
    if (-not (Has-PathEntry)) { $p = (Get-UserPath).TrimEnd(';'); Set-UserPath ($p + ';' + $BinDir); $s.pathAdded = $true }
    Set-State $s; Log 'apply done'
    "applied. Task starts at next logon (now: Start-ScheduledTask $TaskName). New terminals see the PATH."
}
'uninstall' {
    "will: unregister task '$TaskName'; remove '$BinDir' from USER PATH only if this tool added it. Source files untouched."
    Confirm-Change 'Uninstall'
    Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false -ErrorAction SilentlyContinue
    $s = Get-State
    if ($s.pathAdded) { $keep = (Get-UserPath) -split ';' | Where-Object { $_ -and $_.TrimEnd('\').ToLower() -ne $BinDir.TrimEnd('\').ToLower() }; Set-UserPath ($keep -join ';'); $s.pathAdded = $false }
    Set-State $s; Log 'uninstall done'; 'removed.'
}
'model-get' { if (Test-Path $Settings) { $j = Get-Content -Raw $Settings | ConvertFrom-Json; "model=$($j.model) effortLevel=$($j.effortLevel)" } else { 'no settings.json' } }
'model-set' {
    "will set $Settings : model='$Model', effortLevel='$Effort' (other keys untouched; backup kept)"
    Confirm-Change 'Edit settings.json'
    $j = Get-Content -Raw -Encoding UTF8 $Settings | ConvertFrom-Json
    $s = Get-State
    if (-not $s.modelBackup) { $s | Add-Member -Force modelBackup ([pscustomobject]@{ model = $j.model; effortLevel = $j.effortLevel }) }
    Copy-Item $Settings "$Settings.bak-$(Get-Date -Format yyyyMMddHHmmss)"
    $j | Add-Member -Force -NotePropertyName model -NotePropertyValue $Model
    $j | Add-Member -Force -NotePropertyName effortLevel -NotePropertyValue $Effort
    [IO.File]::WriteAllText($Settings, ($j | ConvertTo-Json -Depth 20), (New-Object Text.UTF8Encoding $false))
    Set-State $s; 'done. One-off override: claude --model opus --effort high (or /model, /effort in a session).'
}
'model-unset' {
    Confirm-Change 'Remove model/effortLevel from settings.json (restore saved values if any)'
    $j = Get-Content -Raw -Encoding UTF8 $Settings | ConvertFrom-Json; $s = Get-State
    Copy-Item $Settings "$Settings.bak-$(Get-Date -Format yyyyMMddHHmmss)"
    foreach ($k in 'model','effortLevel') { $j.PSObject.Properties.Remove($k); if ($s.modelBackup -and $s.modelBackup.$k) { $j | Add-Member -NotePropertyName $k -NotePropertyValue $s.modelBackup.$k } }
    [IO.File]::WriteAllText($Settings, ($j | ConvertTo-Json -Depth 20), (New-Object Text.UTF8Encoding $false)); 'done.'
}
'run' {
    # Every start/exit is logged: "is it alive" = read the log (observable side effect).
    if (-not (Test-Path $ClaudeExe)) { Log "FATAL claude.exe missing: $ClaudeExe"; exit 2 }
    $lock = Join-Path $StateDir 'run.lock'
    if ((Test-Path $lock) -and ((Get-Date) - (Get-Item $lock).LastWriteTime).TotalSeconds -lt 90) {
        $old = [int](Get-Content $lock -ErrorAction SilentlyContinue | Select-Object -First 1)
        if ($old -and (Get-Process -Id $old -ErrorAction SilentlyContinue)) { Log "another supervisor alive (pid $old); exit"; exit 0 } }
    $delay = 10
    while ($true) {
        Remove-Item Env:ANTHROPIC_BASE_URL, Env:ANTHROPIC_AUTH_TOKEN -ErrorAction SilentlyContinue
        $t0 = Get-Date
        $argl = @('remote-control'); if ($RcArgs) { $argl += ($RcArgs -split '\s+' | Where-Object { $_ }) }
        $p = Start-Process -FilePath $ClaudeExe -ArgumentList $argl -WorkingDirectory $WorkDir -WindowStyle Hidden -PassThru
        Log "started pid $($p.Id): $ClaudeExe $($argl -join ' ') (cwd $WorkDir)"
        while (-not $p.HasExited) { "$PID" | Set-Content $lock; Start-Sleep -Seconds 30 }
        $up = [int]((Get-Date) - $t0).TotalSeconds
        Log "exited code $($p.ExitCode) after ${up}s; retry in ${delay}s"
        if ($up -gt 120) { $delay = 10 } else { $delay = [Math]::Min($delay * 2, 300) }
        Start-Sleep -Seconds $delay
    }
}
}
