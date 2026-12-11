@echo off
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0Verificar.ps1" %*
set "codigo=%errorlevel%"
pause
exit /b %codigo%
