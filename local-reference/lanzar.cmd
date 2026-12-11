@echo off
setlocal EnableDelayedExpansion
cd /d "%~dp0"
call "%~dp0preparar_node.cmd" >nul 2>nul
set "PYTHONIOENCODING=utf-8"
set "PLAYWRIGHT_BROWSERS_PATH=%~dp0Preparar_PC\navegadores"
if exist ".venv\Scripts\python.exe" (
 set "BOT_PYTHON=%~dp0.venv\Scripts\python.exe"
 ".venv\Scripts\python.exe" %*
 exit /b !errorlevel!
)
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0arranque_windows.ps1" -SoloPreparar
if errorlevel 1 exit /b 1
set "BOT_PYTHON=%~dp0.venv\Scripts\python.exe"
".venv\Scripts\python.exe" %*
exit /b !errorlevel!
