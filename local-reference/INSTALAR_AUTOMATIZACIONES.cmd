@echo off
cd /d "%~dp0"
echo Instala en Odoo: fecha de perdido, borrado definitivo a los 30 dias y limpieza de contactos sin canales.
echo Conserva contactos con dependencias. Los historicos sin fecha empiezan a contar hoy.
call "%~dp0lanzar.cmd" mvp.py instalar-automatizaciones
pause
