@echo off
title Kastrup update
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0kastrup_update.ps1"
pause
