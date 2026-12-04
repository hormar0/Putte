@echo off
:: Putte-Setup.bat v3 - SELF-CONTAINED installer + doctor for Putte (ex-Kastrup) on the bar PC.
:: Double-click, confirm the UAC prompt, wait for "Done", press any key.
:: v3: every step is logged to %USERPROFILE%\Downloads\putte-report.txt (readable from the chat),
::     Python fallback chain = PATH -> Python3* install dirs -> winget -> portable python.org zip,
::     server started via generated Putte-Run.bat so the log always gets both stdout and stderr,
::     report ends with LAN /api/state content + page <title> as proof the TV URL serves.
setlocal EnableExtensions EnableDelayedExpansion
title Putte install (self-contained) v3
set "RPT=%USERPROFILE%\Downloads\putte-report.txt"
> "%RPT%" echo === Putte setup report %DATE% %TIME% ===
echo Report will be written to %RPT%

:: --- run as administrator (firewall + scheduled task) ---
net session >nul 2>&1
if errorlevel 1 (
  echo Requesting administrator rights...
  echo Requesting administrator rights... >> "%RPT%"
  powershell -NoProfile -ExecutionPolicy Bypass -Command "Start-Process -FilePath '%~f0' -Verb RunAs"
  exit /b
)

set "SRC=C:\putte-src"
set "DST=C:\kastrup"
set "REPO=https://github.com/hormar0/Putte.git"
set "BRANCH=putte-news"

:: --- find git ---
set "GIT=git"
where git >nul 2>&1 || set "GIT=C:\Program Files\Git\cmd\git.exe"
"%GIT%" --version >nul 2>&1
if errorlevel 1 (
  echo Git for Windows was not found - install it from https://git-scm.com/download/win and rerun.
  echo GIT NOT FOUND >> "%RPT%"
  pause
  exit /b 1
)

:: --- download the newest files from GitHub ---
echo Downloading newest Putte files from GitHub...
echo --- git --- >> "%RPT%"
if not exist "%SRC%\.git" (
  "%GIT%" clone -b %BRANCH% %REPO% "%SRC%" >> "%RPT%" 2>&1
) else (
  "%GIT%" -C "%SRC%" fetch origin %BRANCH% >> "%RPT%" 2>&1
  "%GIT%" -C "%SRC%" checkout %BRANCH% >> "%RPT%" 2>&1
  "%GIT%" -C "%SRC%" reset --hard origin/%BRANCH% >> "%RPT%" 2>&1
)
if errorlevel 1 ( echo Could not get files from GitHub - check internet. & echo GIT FETCH FAILED >> "%RPT%" & pause & exit /b 1 )
"%GIT%" -C "%SRC%" rev-parse --short HEAD >> "%RPT%" 2>&1
echo OK - git commit: & "%GIT%" -C "%SRC%" rev-parse --short HEAD

:: --- install over C:\kastrup (kastrup.env, tokens and logs are kept) ---
if not exist "%DST%" mkdir "%DST%"
xcopy "%SRC%\app\*" "%DST%\" /E /Y /Q >nul
echo Deployed to %DST% - version: & echo Deployed to %DST% >> "%RPT%"
findstr /C:"VERSION = " "%DST%\kastrup.py" >> "%RPT%" 2>&1
findstr /C:"VERSION = " "%DST%\kastrup.py"
if not exist "%DST%\kastrup.env" copy /Y "%DST%\kastrup.env.example" "%DST%\kastrup.env" >nul

:: --- decode the icon files (they travel as .b64 text inside git) ---
powershell -NoProfile -ExecutionPolicy Bypass -Command "Get-ChildItem '%DST%\static\*.b64' -ErrorAction SilentlyContinue | ForEach-Object { $n = $_.Name.Substring(0, $_.Name.Length - 4); [IO.File]::WriteAllBytes('%DST%\static\' + $n, [Convert]::FromBase64String((Get-Content $_.FullName -Raw))); Write-Output ('Decoded ' + $n) }" >> "%RPT%" 2>&1

:: --- shortcuts with the Putte icon (desktop + Startup); remove old Kastrup shortcuts ---
del "%USERPROFILE%\Desktop\Kastrup.lnk" "%USERPROFILE%\Desktop\Kastrup setup.lnk" "%USERPROFILE%\Desktop\Kastrup update.lnk" "%USERPROFILE%\Desktop\Kastrup settings.url" >nul 2>&1
powershell -NoProfile -ExecutionPolicy Bypass -Command "$ws = New-Object -ComObject WScript.Shell; $d = [Environment]::GetFolderPath('Desktop'); $ico = '%DST%\static\putte-icon.ico,0'; foreach ($s in @(@('Putte','Kastrup.bat'), @('Putte setup','Kastrup_Setup.bat'), @('Putte update','Kastrup_Update.bat'))) { $l = $ws.CreateShortcut($d + '\' + $s[0] + '.lnk'); $l.TargetPath = '%DST%\' + $s[1]; $l.WorkingDirectory = '%DST%'; $l.IconLocation = $ico; $l.Save() }; $l = $ws.CreateShortcut([Environment]::GetFolderPath('Startup') + '\Putte.lnk'); $l.TargetPath = '%DST%\Kastrup.bat'; $l.WorkingDirectory = '%DST%'; $l.WindowStyle = 7; $l.IconLocation = $ico; $l.Save(); [IO.File]::WriteAllText($d + '\Putte settings.url', '[InternetShortcut]' + [char]13 + [char]10 + 'URL=https://localhost:8770/settings' + [char]13 + [char]10 + 'IconFile=%DST%\static\putte-icon.ico' + [char]13 + [char]10 + 'IconIndex=0' + [char]13 + [char]10, [Text.Encoding]::ASCII); Write-Output 'Shortcuts created with the Putte icon.'" >> "%RPT%" 2>&1

:: --- firewall rule + daily auto-update at 08:00 ---
netsh advfirewall firewall delete rule name=Putte-console >nul 2>&1
netsh advfirewall firewall add rule name=Putte-console dir=in action=allow protocol=TCP localport=8770 profile=any >nul
echo --- firewall rule Putte-console --- >> "%RPT%"
netsh advfirewall firewall show rule name=Putte-console >> "%RPT%" 2>&1
schtasks /Create /TN "Putte daily update" /TR "powershell -NoProfile -ExecutionPolicy Bypass -File C:\putte-src\update-putte.ps1" /SC DAILY /ST 08:00 /F >nul 2>&1

:: --- find a working Python: PATH, install dirs, winget, then portable python.org zip ---
echo Looking for Python...
echo --- python --- >> "%RPT%"
powershell -NoProfile -ExecutionPolicy Bypass -Command "$PY=$null; $c=@(); foreach ($c0 in @('py','python','python3')) { try { $s=(Get-Command $c0 -ErrorAction Stop).Source; if ($s -notmatch 'WindowsApps') { $c+=$s } } catch {} }; foreach ($d in @((Join-Path $env:LOCALAPPDATA 'Programs\Python'),'C:\',"$env:ProgramFiles",'C:\Program Files (x86)')) { if (Test-Path $d) { Get-ChildItem -LiteralPath $d -Directory -Filter 'Python3*' -ErrorAction SilentlyContinue | ForEach-Object { $p=Join-Path $_.FullName 'python.exe'; if (Test-Path $p) { $c+=$p } } } }; foreach ($p in @('C:\kastrup\bin\python.exe','C:\kastrup\app\bin\python.exe')) { if (Test-Path $p) { $c+=$p } }; if ($c.Count -gt 0) { $PY=$c[0] }; if (-not $PY) { Write-Output 'No Python on PATH - trying winget install of Python 3.13...'; winget install -e --id Python.Python.3.13 --source winget --accept-source-agreements --accept-package-agreements | Out-Null; Start-Sleep -Seconds 2; foreach ($c0 in @('py','python')) { try { $s=(Get-Command $c0 -ErrorAction Stop).Source; if ($s -notmatch 'WindowsApps') { $PY=$s; break } } catch {} }; if (-not $PY) { $pd=Join-Path $env:LOCALAPPDATA 'Programs\Python'; if (Test-Path $pd) { Get-ChildItem -LiteralPath $pd -Directory -Filter 'Python3*' -ErrorAction SilentlyContinue | ForEach-Object { $p=Join-Path $_.FullName 'python.exe'; if ((Test-Path $p) -and (-not $PY)) { $PY=$p } } } } }; if (-not $PY) { Write-Output 'winget gave no Python - downloading portable Python 3.13.1 from python.org...'; try { $zip='C:\kastrup\py-embed.zip'; Invoke-WebRequest -Uri 'https://www.python.org/ftp/python/3.13.1/python-3.13.1-embed-amd64.zip' -OutFile $zip -TimeoutSec 180; $dst='C:\kastrup\py-embed'; if (Test-Path $dst) { Remove-Item $dst -Recurse -Force }; Expand-Archive -LiteralPath $zip -DestinationPath $dst -Force; $p=Join-Path $dst 'python.exe'; if (Test-Path $p) { $PY=$p } } catch { Write-Output ('portable download failed: ' + $_.Exception.Message) } }; if (-not $PY) { Write-Output 'STILL NO PYTHON - give up'; exit 1 }; $PY | Out-File -FilePath 'C:\kastrup\python-path.txt' -Encoding ascii; Write-Output ('Using python: ' + $PY); & $PY --version" >> "%RPT%" 2>&1
if not exist "%DST%\python-path.txt" ( echo Setup stopped: no Python available on this PC. & echo NO PYTHON >> "%RPT%" & pause & exit /b 1 )
set /p PYEXE=<"%DST%\python-path.txt"
echo Python: %PYEXE%
echo Python: %PYEXE% >> "%RPT%"

:: --- write a tiny runner so the server log gets stdout AND stderr ---
> "%DST%\Putte-Run.bat" echo @"%PYEXE%" kastrup.py ^> putte-start.log 2^>^&1

:: --- python packages (best effort - the web server needs only the standard library) ---
"%PYEXE%" -m pip install --upgrade -r "%DST%\requirements.txt" >nul 2>&1 || echo pip: skipped or failed - the server itself needs only the standard library

:: --- restart or start the server on 8770, then verify localhost + LAN ---
echo Starting/verifying the server...
echo --- server --- >> "%RPT%"
powershell -NoProfile -ExecutionPolicy Bypass -Command "$hd=@{}; if (Test-Path 'C:\kastrup\kastrup.env') { $m=Select-String -Path 'C:\kastrup\kastrup.env' -Pattern 'KASTRUP_PIN' | Select-Object -First 1; if ($m) { $v=$m.Line -replace '.*=',''; $v=$v.Trim().Replace([string][char]34,'').Trim(); if ($v -match '^[0-9]+$') { $hd['X-Putte-Pin']=$v } } }; function Up($u) { try { Invoke-WebRequest -Uri $u -Headers $hd -SkipCertificateCheck -TimeoutSec 4 | Out-Null; return $true } catch { return $false } }; if (Up 'https://127.0.0.1:8770/api/state') { Write-Output 'Putte already running - restarting it via API...'; try { Invoke-WebRequest -Uri 'https://127.0.0.1:8770/api/restart' -Method POST -Headers $hd -Body '{}' -ContentType 'application/json' -SkipCertificateCheck -TimeoutSec 10 | Out-Null } catch {}; Start-Sleep -Seconds 5 } else { Write-Output 'Nothing on 8770 - killing any stale listener, then starting Putte...'; netstat -ano | Select-String ':8770' | Select-String 'LISTENING' | ForEach-Object { $pid=($_.ToString() -split ' +')[-1]; if ($pid -match '^[0-9]+$') { taskkill /PID $pid /F 2>$null | Out-Null } }; Start-Sleep -Seconds 2; Start-Process -FilePath 'C:\kastrup\Putte-Run.bat' -WorkingDirectory 'C:\kastrup' -WindowStyle Minimized; Write-Output 'Started Putte via Putte-Run.bat - log: C:\kastrup\putte-start.log' }; $ok=$false; for ($i=0; $i -lt 15; $i++) { if (Up 'https://127.0.0.1:8770/api/state') { $ok=$true; break }; Start-Sleep -Seconds 2 }; if (-not $ok) { Write-Output 'SERVER DID NOT COME UP - last lines of C:\kastrup\putte-start.log:'; if (Test-Path 'C:\kastrup\putte-start.log') { Get-Content 'C:\kastrup\putte-start.log' -Tail 30 } else { Write-Output '(no log file written - python never launched)' } } else { Write-Output 'Localhost OK: https://127.0.0.1:8770'; $lan=$false; for ($i=0; $i -lt 6; $i++) { if (Up 'https://192.168.86.215:8770/api/state') { $lan=$true; break }; Start-Sleep -Seconds 2 }; if ($lan) { Write-Output 'LAN OK: https://192.168.86.215:8770 answers'; try { $r=Invoke-WebRequest -Uri 'https://192.168.86.215:8770/api/state' -Headers $hd -SkipCertificateCheck -TimeoutSec 5; Write-Output ('LAN /api/state says: ' + $r.Content) } catch { Write-Output 'LAN /api/state fetch failed' }; try { $h=Invoke-WebRequest -Uri 'https://192.168.86.215:8770/' -SkipCertificateCheck -TimeoutSec 5; if ($h.Content -match '<title>([^<]*)</title>') { Write-Output ('page <title>: ' + $Matches[1]) } } catch { Write-Output 'page fetch failed' } } else { Write-Output 'LAN FAIL: https://192.168.86.215:8770 does not answer - Windows firewall rule exists, so suspect antivirus / third-party firewall' } }" >> "%RPT%" 2>&1

:: --- diagnostics into Downloads (readable from the chat) ---
if exist "%DST%\putte-start.log" copy /Y "%DST%\putte-start.log" "%USERPROFILE%\Downloads\putte-start.log" >nul 2>&1
( netstat -ano | findstr :8770 ) > "%USERPROFILE%\Downloads\putte-netstat.txt" 2>&1
echo --- netstat 8770 --- >> "%RPT%"
netstat -ano | findstr :8770 >> "%RPT%" 2>&1

echo.
echo Done. Full report: %RPT%
echo === SUMMARY === >> "%RPT%"
echo Done >> "%RPT%"
echo Open https://192.168.86.215:8770 on the TV.
pause
