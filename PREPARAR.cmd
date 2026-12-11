@echo off
cd /d "%~dp0"
py -3 -m pip install -r requirements.txt
if errorlevel 1 goto fin
if not exist .env copy .env.example .env >nul
py -3 -c "import secrets; print('Genera una clave nueva para PANEL_PASSWORD:'); print(secrets.token_urlsafe(32))"
echo Edita .env y guarda la clave en PANEL_PASSWORD.
:fin
pause
