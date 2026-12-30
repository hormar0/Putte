@echo off
setlocal
title Install Putte
chcp 65001 >nul
rem NOTE: -ExecutionPolicy Bypass may be blocked by EDR/AppLocker policy.
rem If so, ask your admin to allow running this signed local script.

if not exist "%~dp0putte_install.ps1" (
  echo.
  echo   putte_install.ps1 was not found next to this file.
  echo   Extract the full Putte.zip first, then run Install_Putte.bat
  echo   from inside the extracted Putte folder.
  echo.
  if not "%~1"=="/nopause" pause
  exit /b 1
)

powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0putte_install.ps1" %*
set "RC=%ERRORLEVEL%"

if not "%~1"=="/nopause" pause
exit /b %RC%
