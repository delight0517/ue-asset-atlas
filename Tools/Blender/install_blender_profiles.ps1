[CmdletBinding()]
param(
    [ValidatePattern('^\d+\.\d+$')]
    [string]$BlenderVersion = "5.0"
)

$ErrorActionPreference = "Stop"
$source = Join-Path $PSScriptRoot "ue_asset_navigation_profiles"
$destination = Join-Path $env:APPDATA "Blender Foundation\Blender\$BlenderVersion\scripts\addons\ue_asset_navigation_profiles"

if (-not (Test-Path -LiteralPath (Join-Path $source "__init__.py"))) {
    throw "Bundled Blender add-on source is missing: $source"
}

$destinationParent = Split-Path -Parent $destination
if (-not (Test-Path -LiteralPath $destinationParent)) {
    New-Item -ItemType Directory -Path $destinationParent -Force | Out-Null
}

if (Test-Path -LiteralPath $destination) {
    $installedInit = Join-Path $destination "__init__.py"
    if (-not (Test-Path -LiteralPath $installedInit) -or
        -not (Select-String -LiteralPath $installedInit -SimpleMatch "UE Asset Atlas Navigation Profiles" -Quiet)) {
        throw "The destination already exists and is not identified as this add-on. No files were changed: $destination"
    }
} else {
    New-Item -ItemType Directory -Path $destination | Out-Null
}

Copy-Item -LiteralPath (Join-Path $source "__init__.py") -Destination $destination -Force
Copy-Item -LiteralPath (Join-Path $source "LICENSE") -Destination $destination -Force

Write-Output "Installed Blender add-on files to: $destination"
Write-Output "In Blender, enable 'UE Asset Atlas Navigation Profiles' in Edit > Preferences > Add-ons."
Write-Output "Then open the add-on preferences to enable either profile independently."
