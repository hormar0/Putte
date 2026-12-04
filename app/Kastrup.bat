@echo off
title Putte
cd /d "%~dp0"
set "PYEXE="
if exist python-path.txt set /p PYEXE=<python-path.txt
if not defined PYEXE where py >nul 2>nul && set "PYEXE=py"
if not defined PYEXE where python >nul 2>nul && set "PYEXE=python"
if not defined PYEXE (
  echo Python not found - run Putte-Setup.bat once first.
  pause
  exit /b 1
)
echo Starting Putte with %PYEXE% - log: %~dp0putte-start.log
"%PYEXE%" kastrup.py > putte-start.log 2>&1
echo Putte stopped. Last lines of putte-start.log:
powershell -NoProfile -Command "if (Test-Path 'putte-start.log') { Get-Content 'putte-start.log' -Tail 15 }"
pause
