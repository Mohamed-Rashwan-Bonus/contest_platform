@echo off
setlocal EnableExtensions
cd /d "%~dp0"

echo ================================================
echo   Contest Platform  -  Docker LAN Launcher
echo ================================================
echo.

set "PY="
if exist ".venv\Scripts\python.exe" set "PY=.venv\Scripts\python.exe"
if not defined PY where py >nul 2>nul && set "PY=py -3"
if not defined PY where python >nul 2>nul && set "PY=python"
if not defined PY (
  echo [ERROR] Python 3.10+ was not found on PATH.
  pause
  exit /b 1
)

set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"

%PY% scripts\lan_ctl.py check-docker
if errorlevel 1 goto :fail

%PY% scripts\lan_ctl.py limits
if errorlevel 1 goto :fail

echo Starting PostgreSQL and Contest Platform containers ...
docker compose up --build -d
if errorlevel 1 goto :fail

%PY% scripts\lan_ctl.py wait-healthy
if errorlevel 1 goto :fail

%PY% scripts\lan_ctl.py ensure-admin
if errorlevel 1 goto :fail

%PY% scripts\lan_ctl.py summary
start "" "http://localhost:8000/dashboard/"
goto :eof

:fail
echo.
echo [ERROR] LAN startup failed. Review the messages above and retry.
pause
exit /b 1
