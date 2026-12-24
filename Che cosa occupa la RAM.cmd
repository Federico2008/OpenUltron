@echo off
rem Shows which programs use the memory of this PC.
title Che cosa occupa la RAM
chcp 65001 >nul
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Ultron non e installato in questa cartella: manca .venv.
  pause
  exit /b 1
)
echo Conto i programmi aperti...
echo.
".venv\Scripts\python.exe" -m ultron.ram
echo.
pause
