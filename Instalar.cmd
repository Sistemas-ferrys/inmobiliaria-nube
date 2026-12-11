@echo off
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0Instalar.ps1" %*
set "codigo=%errorlevel%"
if not "%codigo%"=="0" echo La operacion ha terminado con incidencias.
pause
exit /b %codigo%
