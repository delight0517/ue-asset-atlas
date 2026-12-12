param(
    [Parameter(Mandatory = $true)]
    [string]$ProjectFile,
    [Parameter(Mandatory = $true)]
    [string]$GlbFile,
    [string]$ContentPath = ''
)

# Headless import of a Blender "Send to Unreal (.glb)" file into one closed project.
$ErrorActionPreference = 'Stop'
$uproject = (Resolve-Path -LiteralPath $ProjectFile).Path
$glb = (Resolve-Path -LiteralPath $GlbFile).Path
$engineVersion = [string](Get-Content -LiteralPath $uproject -Raw | ConvertFrom-Json).EngineAssociation
$engineCmd = "C:\Program Files\Epic Games\UE_$engineVersion\Engine\Binaries\Win64\UnrealEditor-Cmd.exe"
if (-not (Test-Path -LiteralPath $engineCmd)) {
    throw "Unreal commandlet not found: $engineCmd"
}
$running = Get-CimInstance Win32_Process | Where-Object {
    $_.Name -in @('UnrealEditor.exe', 'UnrealEditor-Cmd.exe') -and $_.CommandLine -and
    $_.CommandLine.IndexOf($uproject, [System.StringComparison]::OrdinalIgnoreCase) -ge 0
}
if ($running) {
    throw "The project is open in Unreal. Drag the .glb into the Content Browser instead, or close the editor first."
}

$logDir = Join-Path (Split-Path -Parent $uproject) 'Saved\AtlasImport'
New-Item -ItemType Directory -Path $logDir -Force | Out-Null
$logPath = Join-Path $logDir 'import.log'
$reportPath = Join-Path $logDir 'report.json'
Remove-Item -LiteralPath $reportPath -ErrorAction SilentlyContinue

$script = (Join-Path $PSScriptRoot 'import_atlas_gltf.py').Replace('\', '/')
try {
    $env:ATLAS_GLB = $glb
    $env:ATLAS_DEST = $ContentPath
    $env:ATLAS_REPORT = $reportPath
    & $engineCmd $uproject "-run=pythonscript" "-script=$script" -unattended -nop4 -NullRHI -nosplash -stdout -FullStdOutLogOutput *> $logPath
    $exitCode = $LASTEXITCODE
} finally {
    Remove-Item Env:ATLAS_GLB, Env:ATLAS_DEST, Env:ATLAS_REPORT -ErrorAction SilentlyContinue
}
if (-not (Test-Path -LiteralPath $reportPath)) {
    throw "Import failed (exit code $exitCode). Full log: $logPath"
}
Get-Content -LiteralPath $reportPath -Raw
