@echo off
title Kastrup
cd /d "%~dp0"
where py >nul 2>nul || (echo Python isn't installed. Run Install_Kastrup.bat first. & pause & exit /b 1)
py kastrup.py
if errorlevel 1 (
  echo.
  echo Kastrup stopped. What happened is in %~dp0data\kastrup.log
)
pause
