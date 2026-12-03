@echo off
setlocal EnableExtensions
title Putte - start app with captured output and full status
set "OUT=%USERPROFILE%\Downloads\putte-start.txt"
set "CON=%USERPROFILE%\Downloads\putte-console.txt"
set "DST=C:\kastrup"
> "%OUT%" echo Putte start %date% %time%
> "%CON%" echo console capture %date% %time%
>>"%OUT%" echo --- port 8770 before ---
netstat -ano > "%TEMP%\n1.txt" 2>&1
findstr :8770 "%TEMP%\n1.txt" >> "%OUT%" 2>&1
>>"%OUT%" echo --- old kastrup python processes ---
powershell -NoProfile -Command "Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -like '*kastrup.py*' } | ForEach-Object { $_.ProcessId.ToString() + ' | ' + $_.CommandLine }" >> "%OUT%" 2>&1
>>"%OUT%" echo --- starting app with output captured to putte-console.txt ---
start "Putte" /min /d "%DST%" cmd /c "py kastrup.py >> "%CON%" 2>&1"
ping -n 15 127.0.0.1 >nul 2>&1
>>"%OUT%" echo --- ping ---
curl -k -s -m 5 https://127.0.0.1:8770/api/ping >> "%OUT%" 2>&1
>>"%OUT%" echo.
>>"%OUT%" echo --- port 8770 after ---
netstat -ano > "%TEMP%\n2.txt" 2>&1
findstr :8770 "%TEMP%\n2.txt" >> "%OUT%" 2>&1
>>"%OUT%" echo --- kastrup processes now ---
powershell -NoProfile -Command "Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -like '*kastrup.py*' } | ForEach-Object { $_.ProcessId.ToString() + ' | ' + $_.CommandLine }" >> "%OUT%" 2>&1
>>"%OUT%" echo --- live pages ---
curl -k -s -m 10 https://127.0.0.1:8770/ -o "%USERPROFILE%\Downloads\putte-live-root.html"
curl -k -s -m 10 https://127.0.0.1:8770/tv -o "%USERPROFILE%\Downloads\putte-live-tv.html"
for /f "delims=" %%i in ('findstr /C:"<title>" "%USERPROFILE%\Downloads\putte-live-root.html" 2^>nul') do >>"%OUT%" echo live / title: %%i
for /f "delims=" %%i in ('findstr /C:"<title>" "%USERPROFILE%\Downloads\putte-live-tv.html" 2^>nul') do >>"%OUT%" echo live /tv title: %%i
for /f "delims=" %%i in ('findstr /C:"News" "%USERPROFILE%\Downloads\putte-live-root.html" 2^>nul ^| find /c /v ""') do >>"%OUT%" echo live / News count: %%i
>>"%OUT%" echo --- log tail ---
if exist "%DST%\data\kastrup.log" powershell -NoProfile -Command "Get-Content -Tail 60 '%DST%\data\kastrup.log'" > "%USERPROFILE%\Downloads\putte-log-tail.txt" 2>&1
>>"%OUT%" echo DONE
echo.
echo Report:
type "%OUT%"
echo.
echo Console output (crash?) is in putte-console.txt:
type "%CON%"
pause
