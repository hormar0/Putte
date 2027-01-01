@echo off
setlocal EnableExtensions
title Putte - run the app detached (no console window, cannot be Ctrl+C'd)
set "OUT=%USERPROFILE%\Downloads\putte-run.txt"
set "DST=C:\kastrup"
> "%OUT%" echo Putte run %date% %time%
>>"%OUT%" echo --- kill any old kastrup.py instances (avoids port conflict) ---
powershell -NoProfile -Command "Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -like '*kastrup.py*' } | ForEach-Object { try { $_.Terminate() } catch {} }" >> "%OUT%" 2>&1
ping -n 4 127.0.0.1 >nul 2>&1
>>"%OUT%" echo --- start via pythonw (NO console window) ---
set "PYW=%LOCALAPPDATA%\Programs\Python\Python313\pythonw.exe"
if not exist "%PYW%" set "PYW=pythonw"
pushd "%DST%"
start "Putte" "%PYW%" kastrup.py
popd
ping -n 15 127.0.0.1 >nul 2>&1
>>"%OUT%" echo --- status ---
curl -k -s -m 5 https://127.0.0.1:8770/api/ping >> "%OUT%" 2>&1
>>"%OUT%" echo.
netstat -ano > "%TEMP%\n4.txt" 2>&1
findstr :8770 "%TEMP%\n4.txt" >> "%OUT%" 2>&1
powershell -NoProfile -Command "Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -like '*kastrup.py*' } | ForEach-Object { $_.ProcessId.ToString() + ' | ' + $_.ExecutablePath }" >> "%OUT%" 2>&1
curl -k -s -m 10 https://127.0.0.1:8770/ -o "%USERPROFILE%\Downloads\putte-live-root.html"
for /f "delims=" %%i in ('findstr /C:"<title>" "%USERPROFILE%\Downloads\putte-live-root.html" 2^>nul') do >>"%OUT%" echo live / title: %%i
for /f "delims=" %%i in ('findstr /C:"News" "%USERPROFILE%\Downloads\putte-live-root.html" 2^>nul ^| find /c /v ""') do >>"%OUT%" echo live / News count: %%i
if exist "%DST%\data\kastrup.log" powershell -NoProfile -Command "Get-Content -Tail 25 '%DST%\data\kastrup.log'" > "%USERPROFILE%\Downloads\putte-log-tail.txt" 2>&1
>>"%OUT%" echo DONE - app runs with no window; use the console at https://192.168.86.215:8770
echo.
echo Report:
type "%OUT%"
pause
