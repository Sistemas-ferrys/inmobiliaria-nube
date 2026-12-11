@echo off
cd /d "%~dp0"
call "%~dp0lanzar.cmd" mvp.py contactos-mensuales
 echo Claude debe procesar estos contactos siguiendo CLAUDE.md. Esta ventana no envia mensajes.
pause
