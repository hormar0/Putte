@echo off
setlocal EnableExtensions
title Putte - fresh TV browser + app restart so the dashboard reloads
set "OUT=%USERPROFILE%\Downloads\putte-tv.txt"
set "DST=C:\kastrup"
> "%OUT%" echo Putte TV refresh v3 %date% %time%
>>"%OUT%" echo --- 1. app up? ---
curl -k -s -m 5 https://127.0.0.1:8770/api/ping -o "%TEMP%\p.json"
type "%TEMP%\p.json" >> "%OUT%" 2>&1
>>"%OUT%" echo.
findstr /C:"\"ok\":true" "%TEMP%\p.json" >nul 2>&1
if errorlevel 1 (
  >>"%OUT%" echo app DOWN - starting it
  start "Putte" /min /d "%DST%" py kastrup.py
  ping -n 14 127.0.0.1 >nul 2>&1
  curl -k -s -m 5 https://127.0.0.1:8770/api/ping -o "%TEMP%\p2.json"
  type "%TEMP%\p2.json" >> "%OUT%" 2>&1
  >>"%OUT%" echo.
)
>>"%OUT%" echo --- 2. kill the kiosk browser completely ---
taskkill /F /IM msedge.exe > "%TEMP%\tk.txt" 2>&1
type "%TEMP%\tk.txt" >> "%OUT%" 2>&1
ping -n 5 127.0.0.1 >nul 2>&1
>>"%OUT%" echo --- 3. restart the app (it launches a FRESH kiosk browser and loads /tv) ---
echo {} > "%TEMP%\rs.json"
curl -k -s -m 30 -X POST https://127.0.0.1:8770/api/restart -H "Content-Type: application/json" -d @"%TEMP%\rs.json" >> "%OUT%" 2>&1
>>"%OUT%" echo.
ping -n 25 127.0.0.1 >nul 2>&1
>>"%OUT%" echo --- 4. status after ---
curl -k -s -m 5 https://127.0.0.1:8770/api/ping >> "%OUT%" 2>&1
>>"%OUT%" echo.
netstat -ano > "%TEMP%\n3.txt" 2>&1
findstr :8770 "%TEMP%\n3.txt" >> "%OUT%" 2>&1
powershell -NoProfile -Command "Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -like '*kastrup.py*' -or $_.CommandLine -like '*msedge*' -and $_.CommandLine -like '*kiosk*' } | ForEach-Object { $_.ProcessId.ToString() + ' | ' + ($_.ExecutablePath -replace '.*\\','') + ' | ' + $_.CommandLine.Substring(0, [Math]::Min(120, $_.CommandLine.Length)) }" >> "%OUT%" 2>&1
>>"%OUT%" echo --- 5. live pages ---
curl -k -s -m 10 https://127.0.0.1:8770/tv -o "%USERPROFILE%\Downloads\putte-live-tv.html"
curl -k -s -m 10 https://127.0.0.1:8770/ -o "%USERPROFILE%\Downloads\putte-live-root.html"
for /f "delims=" %%i in ('findstr /C:"<title>" "%USERPROFILE%\Downloads\putte-live-tv.html" 2^>nul') do >>"%OUT%" echo live /tv title: %%i
for /f "delims=" %%i in ('findstr /C:"MEETING ROOM" "%USERPROFILE%\Downloads\putte-live-tv.html" 2^>nul') do >>"%OUT%" echo live /tv brand: %%i
for /f "delims=" %%i in ('findstr /C:"<title>" "%USERPROFILE%\Downloads\putte-live-root.html" 2^>nul') do >>"%OUT%" echo live / title: %%i
for /f "delims=" %%i in ('findstr /C:"News" "%USERPROFILE%\Downloads\putte-live-root.html" 2^>nul ^| find /c /v ""') do >>"%OUT%" echo live / News count: %%i
for /f "delims=" %%i in ('curl -k -s -o nul -w "%%{http_code}" -m 10 https://127.0.0.1:8770/api/news 2^>nul') do >>"%OUT%" echo live /api/news status: %%i
>>"%OUT%" echo --- 6. log tail ---
if exist "%DST%\data\kastrup.log" powershell -NoProfile -Command "Get-Content -Tail 40 '%DST%\data\kastrup.log'" > "%USERPROFILE%\Downloads\putte-log-tail.txt" 2>&1
>>"%OUT%" echo DONE
echo.
echo Report:
type "%OUT%"
pause
