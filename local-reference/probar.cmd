@echo off
cd /d "%~dp0"
call "%~dp0lanzar.cmd" ejecutar_pruebas.py
if errorlevel 1 goto error
pause
exit /b 0
:error
echo Hay pruebas fallidas. No iniciar produccion.
pause
exit /b 1
