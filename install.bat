@echo off
setlocal
cd /d "%~dp0"
echo ==============================================
echo  RedTeam Plan - Instalador (Windows)
echo ==============================================
echo.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0tools\install.ps1" -Root "%~dp0"
if errorlevel 1 (
  echo.
  echo [!] La instalacion termino con errores.
  pause
)
