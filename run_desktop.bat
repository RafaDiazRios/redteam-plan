@echo off
cd /d "%~dp0"
set "PY=python"
if exist ".venv\Scripts\python.exe" set "PY=.venv\Scripts\python.exe"
if not exist "frontend\build\index.html" (
  echo [!] Falta frontend\build. Ejecuta install.bat primero.
  pause
  exit /b 1
)
netstat -aon | findstr :8000 | findstr LISTENING >nul
if not errorlevel 1 (
  echo [*] RedTeam Plan ya esta en marcha: abriendo navegador...
  start "" http://127.0.0.1:8000
  exit /b 0
)
echo [*] Arrancando RedTeam Plan:  http://127.0.0.1:8000  (para parar: stop_desktop.bat)
start "RedTeam Plan" /min "%PY%" -m uvicorn main:app --host 127.0.0.1 --port 8000 --app-dir backend
ping -n 5 127.0.0.1 >nul
start "" http://127.0.0.1:8000
exit /b 0
