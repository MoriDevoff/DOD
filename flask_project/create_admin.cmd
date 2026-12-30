@echo off
setlocal
cd /d "%~dp0"
"%LOCALAPPDATA%\WhereIAm\venv\Scripts\python.exe" -B -m flask --app whereiam create-admin
pause
