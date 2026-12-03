@echo off
title Putte
cd /d "%~dp0"
where py >nul 2>nul || (echo Python isn't installed. Run Install_Kastrup.bat first. & pause & exit /b 1)
set "PYW=%LOCALAPPDATA%\Programs\Python\Python313\pythonw.exe"
if not exist "%PYW%" set "PYW=pythonw"
start "Putte" "%PYW%" kastrup.py
exit /b 0
