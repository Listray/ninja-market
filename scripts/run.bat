@echo off
cd /d "%~dp0\.."
set PYTHONUNBUFFERED=1
python src\app.py
if errorlevel 1 pause
