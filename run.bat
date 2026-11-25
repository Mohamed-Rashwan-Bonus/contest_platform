@echo off
setlocal EnableExtensions
cd /d "%~dp0"

echo ================================================
echo   Contest Platform  -  local development
echo ================================================
echo.

REM ---------- locate Python ----------
set "PY="
where py >nul 2>nul && set "PY=py -3"
if not defined PY where python >nul 2>nul && set "PY=python"
if not defined PY goto :nopython

%PY% -c "import sys; sys.exit(0 if sys.version_info >= (3,10) else 1)" >nul 2>nul
if errorlevel 1 goto :nopython

REM ---------- virtual environment ----------
if not exist ".venv\Scripts\python.exe" (
  echo [1/4] Creating virtual environment .venv ...
  %PY% -m venv .venv
  if errorlevel 1 goto :fail
) else (
  echo [1/4] Virtual environment .venv found.
)

call ".venv\Scripts\activate.bat"
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"

REM ---------- dependencies ----------
if not exist ".venv\.deps-ok" (
  echo [2/4] Installing dependencies ...
  python -m pip install --upgrade pip
  python -m pip install -r requirements.txt
  if errorlevel 1 goto :fail
  echo ok> ".venv\.deps-ok"
) else (
  echo [2/4] Dependencies already installed.
)

REM ---------- database ----------
echo [3/4] Applying database migrations ...
python manage.py migrate --noinput
if errorlevel 1 goto :fail

REM ---------- first admin account ----------
python manage.py shell -c "from django.contrib.auth import get_user_model as g; raise SystemExit(0 if g().objects.filter(is_superuser=True).exists() else 1)" >nul 2>nul
if errorlevel 1 (
  echo.
  echo No admin account yet - create one now for /dashboard/ and /admin/
  python manage.py createsuperuser
)

REM ---------- run ----------
echo [4/4] Starting development server ...
echo.
echo   Contesters : http://localhost:8000/
echo   Dashboard  : http://localhost:8000/dashboard/
echo   Admin      : http://localhost:8000/admin/
echo.
echo   LAN access : use the IPv4 address of this PC, e.g. http://192.168.1.10:8000/
echo   Stop       : Ctrl+C
echo.
python manage.py runserver 0.0.0.0:8000
goto :eof

:nopython
echo.
echo [ERROR] Python 3.10 or newer was not found on this computer.
echo.
echo   1. Download it from https://www.python.org/downloads/windows/
echo   2. During setup tick "Add python.exe to PATH"
echo   3. Close this window, open a new one and double-click run.bat again
echo.
echo NOTE: the "python" shortcut from Microsoft Store is not a real Python
echo       installation and cannot run this project.
echo.
pause
exit /b 1

:fail
echo.
echo [ERROR] Setup failed. Read the messages above, fix the problem and retry.
echo.
pause
exit /b 1
