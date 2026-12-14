@echo off
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0Uninstall-SidePanel.ps1" %*
pause
