@echo off
setlocal
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0Arrancar-Entorno.ps1"
echo.
pause
