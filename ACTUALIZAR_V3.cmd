@echo off
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0ACTUALIZAR_INMOBILIARIA_NUBE_V3.ps1" %*
set "V3_EXIT=%ERRORLEVEL%"
if not "%V3_EXIT%"=="0" echo No se ha completado la actualizacion. Conserve los respaldos.
pause
exit /b %V3_EXIT%
