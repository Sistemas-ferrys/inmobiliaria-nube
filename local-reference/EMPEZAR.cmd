@echo off
cd /d "%~dp0"
call "%~dp0preparar_node.cmd"
if errorlevel 1 (
 echo Copia Node 22 o superior en Preparar_PC\node-vVERSION-win-x64 con node.exe dentro, o instala Node en Windows.
 pause
 exit /b 1
)
if not exist ".env" (
 copy ".env.example" ".env" >nul
 echo Se ha creado .env. Completa las claves de Odoo y Asana en ese archivo.
 notepad ".env"
)
echo Lee LEEME-PRIMERO.md y NUEVAS-FUNCIONES.md para instalar contactos, campanas y automatizaciones de borrado.
echo Siguientes pasos: configurar.cmd, preparar.cmd, sesion.cmd, comprobar.cmd y PRUEBA_GUIADA.cmd.
echo Si ya conservas config.json y data, lee primero ACTUALIZAR.md para migrar sin repetir mensajes.
pause
