@echo off
rem Double-click to start the app. First run installs everything (1-2 minutes).
cd /d "%~dp0"
where py >nul 2>nul && (py -3 run.py & goto end)
where python >nul 2>nul && (python run.py & goto end)
echo Python 3.11+ is required: https://www.python.org/downloads/  (or: winget install Python.Python.3.12)
:end
pause
