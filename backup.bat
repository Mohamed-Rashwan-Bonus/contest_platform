@echo off
setlocal EnableExtensions
cd /d "%~dp0"

if not exist "backups" mkdir "backups"
for /f %%I in ('powershell -NoProfile -Command "(Get-Date).ToUniversalTime().ToString('yyyyMMddTHHmmssZ')"') do set "STAMP=%%I"
set "OUT=backups\contest-%STAMP%.dump"

echo Creating PostgreSQL backup: %OUT%
docker compose exec -T db pg_dump -U contest --format=custom contest > "%OUT%"
if errorlevel 1 (
  del "%OUT%" >nul 2>nul
  echo [ERROR] Backup failed. Make sure Docker Compose db container is running.
  exit /b 1
)

for %%A in ("%OUT%") do if %%~zA EQU 0 (
  del "%OUT%" >nul 2>nul
  echo [ERROR] Backup file is empty.
  exit /b 1
)

echo [OK] Backup saved to %OUT%
