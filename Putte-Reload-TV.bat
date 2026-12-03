@echo off
setlocal EnableExtensions
title Putte - reload the TV dashboard with the new UI
set "OUT=%USERPROFILE%\Downloads\putte-reload.txt"
> "%OUT%" echo Putte TV reload %date% %time%
>>"%OUT%" echo turn TV off...
curl -k -s -X POST https://127.0.0.1:8770/api/tv -H "Content-Type: application/json" -d "{\"on\":false}" >> "%OUT%" 2>&1
ping -n 4 127.0.0.1 >nul 2>&1
>>"%OUT%" echo turn TV on (the app re-navigates the TV browser, loading the new page)...
curl -k -s -X POST https://127.0.0.1:8770/api/tv -H "Content-Type: application/json" -d "{\"on\":true}" >> "%OUT%" 2>&1
ping -n 10 127.0.0.1 >nul 2>&1
curl -k -s https://127.0.0.1:8770/tv -o "%USERPROFILE%\Downloads\putte-live-tv.html"
for /f "delims=" %%i in ('findstr /C:"<title>" "%USERPROFILE%\Downloads\putte-live-tv.html" 2^>nul') do >>"%OUT%" echo live /tv title: %%i
for /f "delims=" %%i in ('findstr /C:"MEETING ROOM" "%USERPROFILE%\Downloads\putte-live-tv.html" 2^>nul') do >>"%OUT%" echo live /tv brand line: %%i
>>"%OUT%" echo DONE - the TV dashboard should now show the new Putte UI
echo.
echo Report:
type "%OUT%"
pause
