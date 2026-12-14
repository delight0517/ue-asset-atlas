@echo off
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0Install-SidePanel.ps1" -StartDaemon %*
if errorlevel 1 pause
