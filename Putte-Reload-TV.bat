@echo off
setlocal EnableExtensions
title Putte - restart app if needed and reload the TV dashboard
set "OUT=%USERPROFILE%\Downloads\putte-reload.txt"
set "DST=C:\kastrup"
> "%OUT%" echo Putte reload v2 %date% %time%
>>"%OUT%" echo --- 1. is the app up? ---
curl -k -s -m 5 https://127.0.0.1:8770/api/ping -o "%TEMP%\ping.json"
for /f "delims=" %%i in ('type "%TEMP%\ping.json" 2^>nul') do >>"%OUT%" echo ping: %%i
findstr /C:"\"ok\":true" "%TEMP%\ping.json" >nul 2>&1
if errorlevel 1 (
  >>"%OUT%" echo app is DOWN - starting it now (minimized)
  pushd "%DST%"
  start "Putte" /min py kastrup.py
  popd
  ping -n 14 127.0.0.1 >nul 2>&1
  curl -k -s -m 5 https://127.0.0.1:8770/api/ping -o "%TEMP%\ping2.json"
  for /f "delims=" %%i in ('type "%TEMP%\ping2.json" 2^>nul') do >>"%OUT%" echo ping after start: %%i
) else (
  >>"%OUT%" echo app is up
)
>>"%OUT%" echo --- 2. kill the kiosk TV browser so it relaunches fresh ---
taskkill /F /IM msedge.exe >nul 2>&1
ping -n 4 127.0.0.1 >nul 2>&1
>>"%OUT%" echo --- 3. toggle TV off/on (app re-navigates the browser to the new page) ---
echo {"on":false}> "%TEMP%\tvoff.json"
echo {"on":true}> "%TEMP%\tvon.json"
curl -k -s -m 20 -X POST https://127.0.0.1:8770/api/tv -H "Content-Type: application/json" -d @"%TEMP%\tvoff.json" >> "%OUT%" 2>&1
ping -n 4 127.0.0.1 >nul 2>&1
curl -k -s -m 30 -X POST https://127.0.0.1:8770/api/tv -H "Content-Type: application/json" -d @"%TEMP%\tvon.json" >> "%OUT%" 2>&1
ping -n 12 127.0.0.1 >nul 2>&1
>>"%OUT%" echo --- 4. verify what the server serves now ---
curl -k -s -m 10 https://127.0.0.1:8770/tv -o "%USERPROFILE%\Downloads\putte-live-tv.html"
curl -k -s -m 10 https://127.0.0.1:8770/ -o "%USERPROFILE%\Downloads\putte-live-root.html"
for /f "delims=" %%i in ('findstr /C:"<title>" "%USERPROFILE%\Downloads\putte-live-tv.html" 2^>nul') do >>"%OUT%" echo live /tv title: %%i
for /f "delims=" %%i in ('findstr /C:"MEETING ROOM" "%USERPROFILE%\Downloads\putte-live-tv.html" 2^>nul') do >>"%OUT%" echo live /tv brand: %%i
for /f "delims=" %%i in ('findstr /C:"<title>" "%USERPROFILE%\Downloads\putte-live-root.html" 2^>nul') do >>"%OUT%" echo live / title: %%i
for /f "delims=" %%i in ('findstr /C:"News" "%USERPROFILE%\Downloads\putte-live-root.html" 2^>nul ^| find /c /v ""') do >>"%OUT%" echo live / News count: %%i
>>"%OUT%" echo --- 5. log tail ---
if exist "%DST%\data\kastrup.log" powershell -NoProfile -Command "Get-Content -Tail 40 '%DST%\data\kastrup.log'" > "%USERPROFILE%\Downloads\putte-log-tail.txt" 2>&1
>>"%OUT%" echo DONE
echo.
echo Report:
type "%OUT%"
pause
