@echo off
setlocal EnableExtensions
cd /d "%~dp0"

echo ================================================
echo   Contest Platform  -  production server
echo   (waitress, DEBUG=0, static files collected)
echo ================================================
echo.

if not exist ".venv\Scripts\python.exe" (
  echo [ERROR] .venv not found. Run run.bat once first to set up the project.
  pause
  exit /b 1
)

call ".venv\Scripts\activate.bat"
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"

REM ---------- environment ----------
if "%DEBUG%"=="" set "DEBUG=0"
if "%ALLOWED_HOSTS%"=="" set "ALLOWED_HOSTS=localhost,127.0.0.1"
if "%ALLOW_SQLITE_PRODUCTION%"=="" set "ALLOW_SQLITE_PRODUCTION=1"
if "%PORT%"=="" set "PORT=8000"

if not exist ".secret_key" (
  echo Generating a random SECRET_KEY into .secret_key ...
  python -c "import secrets, pathlib; pathlib.Path('.secret_key').write_text(secrets.token_urlsafe(48), encoding='utf-8')"
)
set /p SECRET_KEY=<.secret_key
if "%SECRET_KEY%"=="" (
  echo [ERROR] Could not read .secret_key
  pause
  exit /b 1
)

echo Applying migrations ...
python manage.py migrate --noinput
if errorlevel 1 goto :fail

echo Collecting static files ...
python manage.py collectstatic --noinput
if errorlevel 1 goto :fail

echo.
echo Serving on http://0.0.0.0:%PORT%/   (DEBUG=0, ALLOWED_HOSTS=%ALLOWED_HOSTS%)
echo Stop with Ctrl+C
echo.
waitress-serve --listen=0.0.0.0:%PORT% --threads=8 contest.wsgi:application
goto :eof

:fail
echo.
echo [ERROR] Server could not start. See the messages above.
pause
exit /b 1
