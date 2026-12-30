@echo off
title Putte update
:: Putte update - install the newest Putte from GitHub (branch putte-news) over C:\kastrup, then restart Putte.
:: Safe to run any time: kastrup.env, sign-in tokens and logs in C:\kastrup are kept.
if exist "C:\putte-src\update-putte.ps1" (
  powershell -NoProfile -ExecutionPolicy Bypass -File "C:\putte-src\update-putte.ps1"
) else (
  echo Source not cloned yet - cloning once, then updating...
  git clone -b putte-news https://github.com/hormar0/Putte.git "C:\putte-src"
  powershell -NoProfile -ExecutionPolicy Bypass -File "C:\putte-src\update-putte.ps1"
)
pause
