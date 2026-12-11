@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" py -3 -m venv .venv
if errorlevel 1 goto error
".venv\Scripts\python.exe" -m pip install -r requirements-captacion.txt -r requirements-campanas.txt
if errorlevel 1 goto error
".venv\Scripts\python.exe" -m playwright install chromium
if errorlevel 1 goto error
".venv\Scripts\python.exe" captacion\servicio.py --preparar
if errorlevel 1 goto error
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0instalar_captacion.ps1"
if errorlevel 1 goto error
echo Instalacion terminada. Abre el acceso directo Inmobiliaria del escritorio.
pause
exit /b 0
:error
echo No se completo la instalacion. Revisa el mensaje anterior.
pause
exit /b 1
