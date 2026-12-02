@echo off
setlocal
set FOUND=0
for /f "tokens=5" %%a in ('netstat -aon ^| findstr :8000 ^| findstr LISTENING') do (
  taskkill /F /PID %%a >nul 2>nul
  set FOUND=1
)
if "%FOUND%"=="1" (echo [OK] RedTeam Plan detenido.) else (echo [*] No estaba en marcha.)
ping -n 3 127.0.0.1 >nul
