@echo off
:: Putte-Setup.bat v2 - SELF-CONTAINED installer for Putte (ex-Kastrup) on the bar PC.
:: Double-click it and confirm the admin (UAC) prompt. No other downloads needed.
:: v2 fixes the "server does not start" case: finds Python anywhere (py launcher, PATH,
:: Python3* install dirs, bundled bin), auto-installs Python 3.13 via winget if missing,
:: kills ANY stale listener on 8770, starts the server with a log, probes localhost + LAN,
:: and copies the log + netstat into Downloads for remote diagnosis.
setlocal EnableExtensions EnableDelayedExpansion
title Putte install (self-contained)

:: --- run as administrator (needed for firewall + scheduled task) ---
net session >nul 2>&1
if errorlevel 1 (
  echo Requesting administrator rights...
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
  echo Git for Windows was not found. Install it from https://git-scm.com/download/win and run this again.
  pause
  exit /b 1
)

:: --- download the newest files from GitHub ---
if not exist "%SRC%\.git" (
  "%GIT%" clone -b %BRANCH% %REPO% "%SRC%"
) else (
  "%GIT%" -C "%SRC%" fetch origin %BRANCH%
  "%GIT%" -C "%SRC%" checkout %BRANCH%
  "%GIT%" -C "%SRC%" reset --hard origin/%BRANCH%
)
if errorlevel 1 ( echo Could not get the files from GitHub - check the internet connection. & pause & exit /b 1 )
echo Newest Putte files downloaded to %SRC%
"%GIT%" -C "%SRC%" rev-parse --short HEAD

:: --- install over C:\kastrup (kastrup.env, sign-in tokens and logs are kept) ---
if not exist "%DST%" mkdir "%DST%"
xcopy "%SRC%\app\*" "%DST%\" /E /Y /Q >nul
echo Deployed to %DST% - version:
findstr /C:"VERSION = " "%DST%\kastrup.py"
if not exist "%DST%\kastrup.env" copy /Y "%DST%\kastrup.env.example" "%DST%\kastrup.env" >nul

:: --- decode the icon files (they travel as .b64 text inside git) ---
powershell -NoProfile -ExecutionPolicy Bypass -Command "Get-ChildItem '%DST%\static\*.b64' -ErrorAction SilentlyContinue | ForEach-Object { $n = $_.Name.Substring(0, $_.Name.Length - 4); [IO.File]::WriteAllBytes('%DST%\static\' + $n, [Convert]::FromBase64String((Get-Content $_.FullName -Raw))); Write-Host ('Decoded ' + $n) }"

:: --- shortcuts with the Putte icon (desktop + Startup folder); remove old Kastrup shortcuts ---
del "%USERPROFILE%\Desktop\Kastrup.lnk" "%USERPROFILE%\Desktop\Kastrup setup.lnk" "%USERPROFILE%\Desktop\Kastrup update.lnk" "%USERPROFILE%\Desktop\Kastrup settings.url" >nul 2>&1
powershell -NoProfile -ExecutionPolicy Bypass -Command "$ws = New-Object -ComObject WScript.Shell; $d = [Environment]::GetFolderPath('Desktop'); $ico = '%DST%\static\putte-icon.ico,0'; foreach ($s in @(@('Putte','Kastrup.bat'), @('Putte setup','Kastrup_Setup.bat'), @('Putte update','Kastrup_Update.bat'))) { $l = $ws.CreateShortcut($d + '\' + $s[0] + '.lnk'); $l.TargetPath = '%DST%\' + $s[1]; $l.WorkingDirectory = '%DST%'; $l.IconLocation = $ico; $l.Save() }; $l = $ws.CreateShortcut([Environment]::GetFolderPath('Startup') + '\Putte.lnk'); $l.TargetPath = '%DST%\Kastrup.bat'; $l.WorkingDirectory = '%DST%'; $l.WindowStyle = 7; $l.IconLocation = $ico; $l.Save(); [IO.File]::WriteAllText($d + '\Putte settings.url', '[InternetShortcut]' + [char]13 + [char]10 + 'URL=https://localhost:8770/settings' + [char]13 + [char]10 + 'IconFile=%DST%\static\putte-icon.ico' + [char]13 + [char]10 + 'IconIndex=0' + [char]13 + [char]10, [Text.Encoding]::ASCII); Write-Host 'Shortcuts created with the Putte icon.'"

:: --- firewall rule + daily auto-update at 08:00 ---
netsh advfirewall firewall delete rule name=Putte-console >nul 2>&1
netsh advfirewall firewall add rule name=Putte-console dir=in action=allow protocol=TCP localport=8770 profile=any >nul
schtasks /Create /TN "Putte daily update" /TR "powershell -NoProfile -ExecutionPolicy Bypass -File C:\putte-src\update-putte.ps1" /SC DAILY /ST 08:00 /F >nul

:: --- find a working Python; auto-install via winget if none found ---
echo Looking for Python...
powershell -NoProfile -ExecutionPolicy Bypass -Command "$PY=$null; $c=@(); foreach ($c0 in @('py','python','python3')) { try { $s=(Get-Command $c0 -ErrorAction Stop).Source; if ($s -notmatch 'WindowsApps') { $c+=$s } } catch {} }; foreach ($d in @((Join-Path $env:LOCALAPPDATA 'Programs\Python'),'C:\',"$env:ProgramFiles",'C:\Program Files (x86)')) { if (Test-Path $d) { Get-ChildItem -LiteralPath $d -Directory -Filter 'Python3*' -ErrorAction SilentlyContinue | ForEach-Object { $p=Join-Path $_.FullName 'python.exe'; if (Test-Path $p) { $c+=$p } } } }; foreach ($p in @('C:\kastrup\bin\python.exe','C:\kastrup\app\bin\python.exe')) { if (Test-Path $p) { $c+=$p } }; if ($c.Count -gt 0) { $PY=$c[0] } else { Write-Host 'No Python found - installing Python 3.13 with winget...'; winget install -e --id Python.Python.3.13 --source winget --accept-source-agreements --accept-package-agreements | Out-Null; Start-Sleep -Seconds 2; foreach ($c0 in @('py','python')) { try { $s=(Get-Command $c0 -ErrorAction Stop).Source; if ($s -notmatch 'WindowsApps') { $PY=$s; break } } catch {} }; if (-not $PY) { $pd=Join-Path $env:LOCALAPPDATA 'Programs\Python'; if (Test-Path $pd) { Get-ChildItem -LiteralPath $pd -Directory -Filter 'Python3*' -ErrorAction SilentlyContinue | ForEach-Object { $p=Join-Path $_.FullName 'python.exe'; if ((Test-Path $p) -and (-not $PY)) { $PY=$p } } } } }; if (-not $PY) { Write-Host 'STILL NO PYTHON - install Python 3 from https://www.python.org/downloads/ and rerun this bat.'; exit 1 }; $PY | Out-File -FilePath 'C:\kastrup\python-path.txt' -Encoding ascii; Write-Host 'Using python:' $PY; & $PY --version"
if not exist "%DST%\python-path.txt" ( echo Setup stopped: no Python available on this PC. & pause & exit /b 1 )
set /p PYEXE=<"%DST%\python-path.txt"
echo Python: %PYEXE%

:: --- python packages (best effort - the web server itself only needs the standard library) ---
"%PYEXE%" -m pip install --upgrade -r "%DST%\requirements.txt" >nul 2>&1 || echo pip: some packages could not be installed - continuing anyway

:: --- restart or start the server on port 8770, then verify localhost + LAN ---
powershell -NoProfile -ExecutionPolicy Bypass -Command "$hd=@{}; if (Test-Path 'C:\kastrup\kastrup.env') { $m=Select-String -Path 'C:\kastrup\kastrup.env' -Pattern 'KASTRUP_PIN' | Select-Object -First 1; if ($m) { $v=$m.Line -replace '.*=',''; $v=$v.Trim().Replace([string][char]34,'').Trim(); if ($v -match '^[0-9]+$') { $hd['X-Putte-Pin']=$v } } }; function Up($u) { try { Invoke-WebRequest -Uri $u -Headers $hd -SkipCertificateCheck -TimeoutSec 4 | Out-Null; return $true } catch { return $false } }; if (Up 'https://127.0.0.1:8770/api/state') { Write-Host 'Putte is already running - asking it to restart with the new code...'; try { Invoke-WebRequest -Uri 'https://127.0.0.1:8770/api/restart' -Method POST -Headers $hd -Body '{}' -ContentType 'application/json' -SkipCertificateCheck -TimeoutSec 10 | Out-Null } catch {}; Start-Sleep -Seconds 5 } else { Write-Host 'Nothing on 8770 - killing any stale listener, then starting Putte...'; netstat -ano | Select-String ':8770' | Select-String 'LISTENING' | ForEach-Object { $pid=($_.ToString() -split ' +')[-1]; if ($pid -match '^[0-9]+$') { taskkill /PID $pid /F 2>$null | Out-Null } }; Start-Sleep -Seconds 2; $py=(Get-Content 'C:\kastrup\python-path.txt' -Raw).Trim(); Start-Process -FilePath $py -ArgumentList 'kastrup.py' -WorkingDirectory 'C:\kastrup' -WindowStyle Minimized -RedirectStandardOutput 'C:\kastrup\putte-start.log' -RedirectStandardError 'C:\kastrup\putte-start.log'; Write-Host 'Started Putte - log: C:\kastrup\putte-start.log' }; $ok=$false; for ($i=0; $i -lt 15; $i++) { if (Up 'https://127.0.0.1:8770/api/state') { $ok=$true; break }; Start-Sleep -Seconds 2 }; if (-not $ok) { Write-Host 'SERVER DID NOT COME UP - last lines of C:\kastrup\putte-start.log:'; if (Test-Path 'C:\kastrup\putte-start.log') { Get-Content 'C:\kastrup\putte-start.log' -Tail 30 } else { Write-Host '(no log file written - python never launched)' } } else { Write-Host 'Localhost OK: https://127.0.0.1:8770'; $lan=$false; for ($i=0; $i -lt 6; $i++) { if (Up 'https://192.168.86.215:8770/api/state') { $lan=$true; break }; Start-Sleep -Seconds 2 }; if ($lan) { Write-Host 'LAN OK: https://192.168.86.215:8770 answers' } else { Write-Host 'LAN FAIL: https://192.168.86.215:8770 does not answer - firewall rule Putte-console (TCP 8770, all profiles) exists, so check antivirus / third-party firewall' } }"

:: --- leave diagnostics in Downloads (readable from the chat) ---
if exist "%DST%\putte-start.log" copy /Y "%DST%\putte-start.log" "%USERPROFILE%\Downloads\putte-start.log" >nul 2>&1
( netstat -ano | findstr :8770 ) > "%USERPROFILE%\Downloads\putte-netstat.txt" 2>&1

echo.
echo Done. Putte updates itself from GitHub every day at 08:00.
echo Open https://192.168.86.215:8770 on the TV. If it fails, the window above shows LAN OK / LAN FAIL plus the log tail.
pause
