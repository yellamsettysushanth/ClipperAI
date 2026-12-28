@echo off
title Clipper.ai
if not exist "%~dp0windows\launch.ps1" (
  echo Please extract the whole zip first: right-click it and choose Extract All.
  echo Then open the extracted folder and run Start-Windows.bat again.
  pause
  exit /b 1
)
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0windows\launch.ps1"
if errorlevel 1 (
  echo.
  echo Clipper.ai stopped. If there is an error, it is shown above.
  pause
)
