@echo off
setlocal
cd /d "%~dp0"
set "PYTHONUTF8=1"
if not defined ADRS_HOME set "ADRS_HOME=%~dp0..\ADRS-main"
set "PY=%ADRS_HOME%\.venv\Scripts\python.exe"
if not exist "%PY%" set "PY=python"
"%PY%" -X utf8 run.py %*
exit /b %errorlevel%
