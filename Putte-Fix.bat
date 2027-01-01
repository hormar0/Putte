@echo off
setlocal EnableExtensions
title Putte fix - start app, capture live state
set "OUT=%USERPROFILE%\Downloads\putte-fix.txt"
set "DST=C:\kastrup"
> "%OUT%" echo Putte fix %date% %time%
>>"%OUT%" echo --- configured port ---
findstr /C:"KASTRUP_PORT" "%DST%\kastrup.env" >> "%OUT%" 2>&1
>>"%OUT%" echo --- port 8770 before ---
netstat -ano > "%TEMP%\ns1.txt" 2>&1
findstr :8770 "%TEMP%\ns1.txt" >> "%OUT%" 2>&1
findstr :8770 "%TEMP%\ns1.txt" >nul 2>&1
if errorlevel 1 (
  >>"%OUT%" echo nothing on 8770 - starting app now
  where py >nul 2>&1
  if errorlevel 1 (>>"%OUT%" echo WARNING: py not on PATH in this window)
  pushd "%DST%"
  start "Putte" /min py kastrup.py
  popd
  ping -n 12 127.0.0.1 >nul 2>&1
) else (
  >>"%OUT%" echo app already listening on 8770
)
>>"%OUT%" echo --- port 8770 after ---
netstat -ano > "%TEMP%\ns2.txt" 2>&1
findstr :8770 "%TEMP%\ns2.txt" >> "%OUT%" 2>&1
>>"%OUT%" echo --- kastrup processes ---
powershell -NoProfile -Command "Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -like '*kastrup*' } | ForEach-Object { $_.ProcessId.ToString() + ' | ' + $_.ExecutablePath + ' | ' + $_.CommandLine }" >> "%OUT%" 2>&1
>>"%OUT%" echo --- live pages ---
curl -k -s https://127.0.0.1:8770/ -o "%USERPROFILE%\Downloads\putte-live-root.html"
curl -k -s https://127.0.0.1:8770/static/console.html -o "%USERPROFILE%\Downloads\putte-live-console.html"
dir "%USERPROFILE%\Downloads\putte-live-root.html" "%USERPROFILE%\Downloads\putte-live-console.html" >> "%OUT%" 2>&1
for /f "delims=" %%i in ('findstr /C:"<title>" "%USERPROFILE%\Downloads\putte-live-root.html" 2^>nul') do >>"%OUT%" echo live root title: %%i
for /f "delims=" %%i in ('findstr /C:"<title>" "%USERPROFILE%\Downloads\putte-live-console.html" 2^>nul') do >>"%OUT%" echo live console title: %%i
for /f "delims=" %%i in ('findstr /C:"News" "%USERPROFILE%\Downloads\putte-live-console.html" 2^>nul ^| find /c /v ""') do >>"%OUT%" echo live console News count: %%i
for /f "delims=" %%i in ('curl -k -s -o nul -w "%%{http_code}" https://127.0.0.1:8770/api/news 2^>nul') do >>"%OUT%" echo live /api/news status: %%i
>>"%OUT%" echo --- log tail ---
if exist "%DST%\data\kastrup.log" (
  powershell -NoProfile -Command "Get-Content -Tail 100 '%DST%\data\kastrup.log'" > "%USERPROFILE%\Downloads\putte-log-tail.txt" 2>&1
  >>"%OUT%" echo log tail saved to Downloads\putte-log-tail.txt
) else (
  >>"%OUT%" echo no log file at %DST%\data\kastrup.log
)
>>"%OUT%" echo DONE
echo Report: %OUT%
type "%OUT%"
pause
