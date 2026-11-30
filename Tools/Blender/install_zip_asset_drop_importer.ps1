$ErrorActionPreference = "Stop"

$addonName = "zip_asset_drop_importer"
$sourceDir = Join-Path $PSScriptRoot $addonName
$blenderVersion = if ($env:BLENDER_VERSION) { $env:BLENDER_VERSION } else { "5.0" }
$addonRoot = Join-Path $env:APPDATA "Blender Foundation\Blender\$blenderVersion\scripts\addons"
$destination = Join-Path $addonRoot $addonName
$sourceFile = Join-Path $sourceDir "__init__.py"
$destinationFile = Join-Path $destination "__init__.py"

if (-not (Test-Path -LiteralPath $sourceFile -PathType Leaf)) {
    throw "Add-on source file was not found: $sourceFile"
}
New-Item -ItemType Directory -Path $addonRoot -Force | Out-Null

if (Test-Path -LiteralPath $destinationFile -PathType Leaf) {
    $sourceHash = (Get-FileHash -LiteralPath $sourceFile -Algorithm SHA256).Hash
    $installedHash = (Get-FileHash -LiteralPath $destinationFile -Algorithm SHA256).Hash
    if ($sourceHash -eq $installedHash) {
        Write-Output "Already installed with matching SHA256: $sourceHash"
        exit 0
    }
    $backup = "$destination.backup-$(Get-Date -Format 'yyyyMMdd-HHmmss')"
    Move-Item -LiteralPath $destination -Destination $backup
    Write-Output "Previous add-on preserved at $backup"
}

New-Item -ItemType Directory -Path $destination -Force | Out-Null
Copy-Item -LiteralPath $sourceFile -Destination $destinationFile -Force
$installedHash = (Get-FileHash -LiteralPath $destinationFile -Algorithm SHA256).Hash
if ($installedHash -ne (Get-FileHash -LiteralPath $sourceFile -Algorithm SHA256).Hash) {
    throw "Installed add-on hash does not match the source."
}
Write-Output "Installed $addonName for Blender $blenderVersion"
Write-Output "SHA256: $installedHash"
Write-Output "Restart Blender, then enable the add-on under Edit > Preferences > Add-ons."
