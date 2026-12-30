@echo off
setlocal
cd /d "%~dp0"
"%LOCALAPPDATA%\WhereIAm\venv\Scripts\python.exe" -B run.py
if errorlevel 1 pause
