@echo off
title Kastrup setup
cd /d "%~dp0"
where py >nul 2>nul || (echo Python isn't installed. Run Install_Kastrup.bat first. & pause & exit /b 1)
py kastrup.py --setup
pause
