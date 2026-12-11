@echo off
cd /d "%~dp0"
py -3 -m cloud.check_connections
pause
