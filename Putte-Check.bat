@echo off
setlocal EnableExtensions
title Putte check
set "OUT=%USERPROFILE%\Downloads\putte-check.txt"
set "DST=C:\kastrup"
set "SRC=C:\putte-src"
set "GIT=git"
where git >nul 2>&1 || set "GIT=C:\Program Files\Git\cmd\git.exe"
> "%OUT%" echo Putte check %date% %time%
>>"%OUT%" echo === git repo %SRC% ===
if exist "%SRC%\.git" (
  for /f "delims=" %%i in ('"%GIT%" -C "%SRC%" log -1 --format="%%h %%cd %%s" 2^>nul') do >>"%OUT%" echo last commit: %%i
  for /f "delims=" %%i in ('"%GIT%" -C "%SRC%" branch --show-current 2^>nul') do >>"%OUT%" echo branch: %%i
  for /f "delims=" %%i in ('"%GIT%" -C "%SRC%" grep -c -i "news" app\static\console.html 2^>nul') do >>"%OUT%" echo news matches in repo console.html: %%i
  for /f "delims=" %%i in ('"%GIT%" -C "%SRC%" grep -c "api/news" app\kastrup.py 2^>nul') do >>"%OUT%" echo api/news in repo kastrup.py: %%i
) else (
  >>"%OUT%" echo NO .git in %SRC% - repo never cloned
)
>>"%OUT%" echo.
>>"%OUT%" echo === installed files in %DST% ===
if exist "%DST%\kastrup.py" (>>"%OUT%" echo kastrup.py exists) else (>>"%OUT%" echo kastrup.py MISSING)
if exist "%DST%\Kastrup.bat" (>>"%OUT%" echo Kastrup.bat content:) else (>>"%OUT%" echo Kastrup.bat MISSING)
>>"%OUT%" type "%DST%\Kastrup.bat" 2^>nul
for /f "delims=" %%i in ('findstr /C:"<title>Putte</title>" "%DST%\static\console.html" 2^>nul') do >>"%OUT%" echo console.html title line: %%i
for /f "delims=" %%i in ('findstr /C:"News" "%DST%\static\console.html" 2^>nul ^| find /c /v ""') do >>"%OUT%" echo News occurrences in installed console.html: %%i
for /f "delims=" %%i in ('findstr /C:"X-Putte-Pin" "%DST%\static\console.html" 2^>nul ^| find /c /v ""') do >>"%OUT%" echo X-Putte-Pin in installed console.html: %%i
for /f "delims=" %%i in ('findstr /C:"/api/news" "%DST%\kastrup.py" 2^>nul ^| find /c /v ""') do >>"%OUT%" echo api/news in installed kastrup.py: %%i
for /f "delims=" %%i in ('findstr /C:"PutteError" "%DST%\kastrup.py" 2^>nul ^| find /c /v ""') do >>"%OUT%" echo PutteError in installed kastrup.py: %%i
>>"%OUT%" echo static folder:
>>"%OUT%" dir "%DST%\static" 2^>nul
>>"%OUT%" echo.
>>"%OUT%" echo === running processes (kastrup/putte) ===
>>"%OUT%" powershell -NoProfile -Command "Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -like '*kastrup*' -or $_.CommandLine -like '*putte*' } | ForEach-Object { $_.ProcessId.ToString() + '  ' + $_.ExecutablePath + '  ' + $_.CommandLine }" 2^>nul
>>"%OUT%" echo.
>>"%OUT%" echo === port 8770 ===
>>"%OUT%" netstat -ano 2^>nul ^| findstr :8770
>>"%OUT%" echo.
>>"%OUT%" echo === live server responses ===
curl -k -s https://127.0.0.1:8770/ -o "%USERPROFILE%\Downloads\putte-live-root.html" 2>>"%OUT%"
curl -k -s https://127.0.0.1:8770/static/console.html -o "%USERPROFILE%\Downloads\putte-live-console.html" 2>>"%OUT%"
for /f "delims=" %%i in ('findstr /C:"<title>" "%USERPROFILE%\Downloads\putte-live-root.html" 2^>nul') do >>"%OUT%" echo live root title: %%i
for /f "delims=" %%i in ('findstr /C:"<title>" "%USERPROFILE%\Downloads\putte-live-console.html" 2^>nul') do >>"%OUT%" echo live console title: %%i
for /f "delims=" %%i in ('findstr /C:"News" "%USERPROFILE%\Downloads\putte-live-console.html" 2^>nul ^| find /c /v ""') do >>"%OUT%" echo live console News occurrences: %%i
for /f "delims=" %%i in ('curl -k -s -o nul -w "%%{http_code}" https://127.0.0.1:8770/api/news 2^>nul') do >>"%OUT%" echo live /api/news HTTP status: %%i
>>"%OUT%" echo.
>>"%OUT%" echo === shortcuts ===
>>"%OUT%" dir "%USERPROFILE%\Desktop\Putte*" 2^>nul
>>"%OUT%" dir "%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\Putte*" 2^>nul
>>"%OUT%" echo.
>>"%OUT%" echo DONE
endlocal
echo Full report in %OUT%:
type "%OUT%"
pause
