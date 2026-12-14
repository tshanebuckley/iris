@echo off
rem Double-click to add Cellpose to an installed recap.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0install-cellpose.ps1"
echo.
pause
