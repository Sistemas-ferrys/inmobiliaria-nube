@echo off
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0INSTALAR_NUEVA_V3.ps1"
set "result=%errorlevel%"
pause
exit /b %result%
