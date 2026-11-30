@echo off
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0Installer\Uninstall-UEAssetAtlas.ps1" -RemoveAddons
pause
