@echo off
setlocal
cd /d "%~dp0"
set "PYTHON=%LOCALAPPDATA%\WhereIAm\venv\Scripts\python.exe"
if exist "..\runtime\python.exe" set "PYTHON=%~dp0..\runtime\python.exe"
"%PYTHON%" -B -m flask --app whereiam create-admin
pause
