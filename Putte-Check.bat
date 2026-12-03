@echo off
:: Putte-Check.bat - diagnostics: what is installed in C:\kastrup, what is running, what the server serves NOW.
:: Double-click, then tell Vibe to read putte-check.txt in Downloads.
setlocal EnableExtensions
title Putte check
set "OUT=%USERPROFILE%\Downloads\putte-check.txt"
set "DST=C:\kastrup"
set "SRC=C:\putte-src"
> "%OUT%" echo Putte check %date% %time%

:log
echo %*
>> "%OUT%" echo %*
exit /b

call :log "=== git repo in %SRC% ==="
set "GIT=git"
where git >nul 2>&1 || set "GIT=C:\Program Files\Git\cmd\git.exe"
if exist "%SRC%\.git" (
  for /f "delims=" %%i in ('"%GIT%" -C "%SRC%" log -1 --format="%%h %%cd %%s"') do call :log "last commit: %%i"
  for /f "delims=" %%i in ('"%GIT%" -C "%SRC%" branch --show-current') do call :log "branch: %%i"
  call :log "console.html on branch has News tab:"
  for /f "delims=" %%i in ('"%GIT%" -C "%SRC%" grep -c -i "news" app\static\console.html 2^>nul') do call :log "  news matches in repo console.html: %%i"
) else (
  call :log "NO .git in %SRC% - repo was never cloned"
)

call :log ""
call :log "=== installed files in %DST% ==="
if exist "%DST%\kastrup.py" (call :log "kastrup.py exists") else (call :log "kastrup.py MISSING")
for /f "delims=" %%i in ('findstr /C:"<title>Putte</title>" "%DST%\static\console.html" 2^>nul') do call :log "console.html title line: %%i"
for /f "delims=" %%i in ('findstr /C:"X-Putte-Pin" "%DST%\static\console.html" 2^>nul ^| find /c /v ""') do call :log "X-Putte-Pin occurrences in console.html: %%i"
for /f "delims=" %%i in ('findstr /C:"News" "%DST%\static\console.html" 2^>nul ^| find /c /v ""') do call :log "News occurrences in console.html: %%i"
for /f "delims=" %%i in ('findstr /C:"/api/news" "%DST%\kastrup.py" 2^>nul ^| find /c /v ""') do call :log "/api/news in kastrup.py: %%i"
for /f "delims=" %%i in ('findstr /C:"X-Putte-Pin" "%DST%\kastrup.py" 2^>nul ^| find /c /v ""') do call :log "X-Putte-Pin in kastrup.py: %%i"
call :log "static folder:"
dir "%DST%\static" 2>nul | findstr /R ".*" 
>> "%OUT%" dir "%DST%\static" 2>nul

call :log ""
call :log "=== running Putte/python processes ==="
powershell -NoProfile -Command "Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -like '*kastrup*' -or $_.CommandLine -like '*putte*' } | ForEach-Object { $_.ProcessId.ToString() + '  ' + $_.CommandLine }" 2>nul | Tee-Object -FilePath "%OUT%" -Append

call :log ""
call :log "=== port 8770 ==="
netstat -ano 2>nul | findstr :8770 | Tee-Object -FilePath "%OUT%" -Append

call :log ""
call :log "=== what the server serves RIGHT NOW (live HTTP) ==="
curl -k -s https://127.0.0.1:8770/ -o "%USERPROFILE%\Downloads\putte-live-root.html" 2>>"%OUT%"
curl -k -s https://127.0.0.1:8770/static/console.html -o "%USERPROFILE%\Downloads\putte-live-console.html" 2>>"%OUT%"
for /f "delims=" %%i in ('findstr /C:"<title>" "%USERPROFILE%\Downloads\putte-live-root.html" 2^>nul') do call :log "live root title: %%i"
for /f "delims=" %%i in ('findstr /C:"<title>" "%USERPROFILE%\Downloads\putte-live-console.html" 2^>nul') do call :log "live console.html title: %%i"
for /f "delims=" %%i in ('findstr /C:"News" "%USERPROFILE%\Downloads\putte-live-console.html" 2^>nul ^| find /c /v ""') do call :log "live console.html News occurrences: %%i"
curl -k -s -o nul -w "live /api/news HTTP status: %%{http_code}" https://127.0.0.1:8770/api/news 2>>"%OUT%" | Tee-Object -FilePath "%OUT%" -Append
call :log ""

call :log "=== shortcuts ==="
dir "%USERPROFILE%\Desktop\Putte*" 2>nul | Tee-Object -FilePath "%OUT%" -Append
dir "%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\Putte*" 2>nul | Tee-Object -FilePath "%OUT%" -Append

call :log ""
call :log "DONE - full report in %OUT%"
echo.
echo Full report written to %OUT% - and shown here:
type "%OUT%"
pause
