@echo off
rem Cambia solo el entorno del proceso actual; no modifica el PATH de Windows.
set "NODE_EXE="
for /d %%D in ("%~dp0Preparar_PC\node-v*-win-x64") do (
 if exist "%%~fD\node.exe" set "NODE_EXE=%%~fD\node.exe"
)
if defined NODE_EXE goto portable
for /f "delims=" %%N in ('where node 2^>nul') do if not defined NODE_EXE set "NODE_EXE=%%N"
if not defined NODE_EXE exit /b 1
exit /b 0
:portable
for %%N in ("%NODE_EXE%") do set "PATH=%%~dpN;%PATH%"
exit /b 0
