@echo off
:: Putte-Setup.bat - SELF-CONTAINED installer. Gets all files from the GitHub putte-news branch.
:: Double-click it and confirm the admin (UAC) prompt. No other downloads needed.
setlocal EnableExtensions EnableDelayedExpansion
title Putte install (self-contained)

:: --- make sure we run as administrator (needed for firewall + scheduled task) ---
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
set "FRESH=1"
if exist "%DST%\kastrup.py" set "FRESH=0"
if not exist "%DST%" mkdir "%DST%"
xcopy "%SRC%\app\*" "%DST%\" /E /Y /Q >nul
echo Deployed to %DST% - version:
findstr /C:"VERSION = " "%DST%\kastrup.py"
if not exist "%DST%\kastrup.env" copy /Y "%DST%\kastrup.env.example" "%DST%\kastrup.env" >nul

:: --- decode the icon files (they travel as .b64 text inside git) ---
powershell -NoProfile -ExecutionPolicy Bypass -Command "Get-ChildItem '%DST%\static\*.b64' -ErrorAction SilentlyContinue | ForEach-Object { $n = $_.Name -replace '\.b64$',''; [IO.File]::WriteAllBytes('%DST%\static\' + $n, [Convert]::FromBase64String((Get-Content $_.FullName -Raw))); Write-Host ('Decoded ' + $n) }"

:: --- python + dependencies (only needed on a fresh install) ---
if "%FRESH%"=="1" (
  set "PATH=%PATH%;%LOCALAPPDATA%\Programs\Python\Python313\Scripts;%LOCALAPPDATA%\Programs\Python\Python313;%LOCALAPPDATA%\Microsoft\WindowsApps"
  where py >nul 2>&1 || winget install -e --id Python.Python.3.13 --source winget --accept-source-agreements --accept-package-agreements
  py -m pip install --upgrade -r "%DST%\requirements.txt"
  py -m playwright install chromium
)

:: --- shortcuts with the Putte icon (desktop + Startup folder); remove old Kastrup shortcuts ---
del "%USERPROFILE%\Desktop\Kastrup.lnk" "%USERPROFILE%\Desktop\Kastrup setup.lnk" "%USERPROFILE%\Desktop\Kastrup update.lnk" "%USERPROFILE%\Desktop\Kastrup settings.url" >nul 2>&1
powershell -NoProfile -ExecutionPolicy Bypass -Command "$ws = New-Object -ComObject WScript.Shell; $d = [Environment]::GetFolderPath('Desktop'); $ico = '%DST%\static\putte-icon.ico,0'; foreach ($s in @(@('Putte','Kastrup.bat'), @('Putte setup','Kastrup_Setup.bat'), @('Putte update','Kastrup_Update.bat'))) { $l = $ws.CreateShortcut($d + '\' + $s[0] + '.lnk'); $l.TargetPath = '%DST%\' + $s[1]; $l.WorkingDirectory = '%DST%'; $l.IconLocation = $ico; $l.Save() }; $l = $ws.CreateShortcut([Environment]::GetFolderPath('Startup') + '\Putte.lnk'); $l.TargetPath = '%DST%\Kastrup.bat'; $l.WorkingDirectory = '%DST%'; $l.WindowStyle = 7; $l.IconLocation = $ico; $l.Save(); [IO.File]::WriteAllText($d + '\Putte settings.url', '[InternetShortcut]' + [char]13 + [char]10 + 'URL=https://localhost:8770/settings' + [char]13 + [char]10 + 'IconFile=%DST%\static\putte-icon.ico' + [char]13 + [char]10 + 'IconIndex=0' + [char]13 + [char]10, [Text.Encoding]::ASCII); Write-Host 'Shortcuts created with the Putte icon.'"

:: --- firewall rule + daily auto-update at 08:00 ---
netsh advfirewall firewall delete rule name=Putte-console >nul 2>&1
netsh advfirewall firewall add rule name=Putte-console dir=in action=allow protocol=TCP localport=8770 profile=any >nul
schtasks /Create /TN "Putte daily update" /TR "powershell -NoProfile -ExecutionPolicy Bypass -File C:\putte-src\update-putte.ps1" /SC DAILY /ST 08:00 /F >nul

:: --- ensure the v1.21 server (binds 0.0.0.0) owns port 8770 ---
powershell -NoProfile -ExecutionPolicy Bypass -Command "$PYEXE=$null; foreach ($c in @('py','python')) { try { $PYEXE=(Get-Command $c -ErrorAction Stop).Source; break } catch {} }; if (-not $PYEXE) { foreach ($p in @((Join-Path $env:LOCALAPPDATA 'Programs\Python\Python313\python.exe'),'C:\Python313\python.exe','C:\Program Files\Python313\python.exe')) { if (Test-Path $p) { $PYEXE=$p; break } } }; if (-not $PYEXE) { Write-Host 'NO PYTHON FOUND - install Python 3.13 (winget install -e --id Python.Python.3.13) then rerun this bat'; exit 1 }; Write-Host 'Using python: ' $PYEXE; $pin=''; if (Test-Path '%DST%\kastrup.env') { $m = Select-String -Path '%DST%\kastrup.env' -Pattern '^\s*KASTRUP_PIN\s*=\s*\x22?(\d+)\x22?'; if ($m) { $pin = $m.Matches[0].Groups[1].Value } }; $hd=@{}; if ($pin) { $hd['X-Putte-Pin']=$pin }; try { Invoke-WebRequest -Uri 'https://127.0.0.1:8770/api/restart' -Method POST -Headers $hd -Body '{}' -ContentType 'application/json' -SkipCertificateCheck -TimeoutSec 10 | Out-Null; Write-Host 'restart API called' } catch { Write-Host 'restart API failed (ok if nothing was running)' }; Start-Sleep -Seconds 4; function Up($u) { try { Invoke-WebRequest -Uri $u -Headers $hd -SkipCertificateCheck -TimeoutSec 5 | Out-Null; return $true } catch { return $false } }; $lan='https://192.168.86.215:8770/api/state'; if (Up 'https://127.0.0.1:8770/api/state') { if (Up $lan) { Write-Host 'LAN OK already: https://192.168.86.215:8770' } else { Write-Host 'localhost OK but LAN FAIL - old process holds 8770 on 127.0.0.1 only; killing it and starting v1.21'; $line=(netstat -ano | Select-String ':8770' | Select-Object -First 1).ToString(); $pid=($line -split '\s+')[-1]; if ($pid -match '^\d+$') { taskkill /PID $pid /F | Out-Null }; Start-Sleep -Seconds 2; Start-Process -FilePath $PYEXE -ArgumentList 'kastrup.py' -WorkingDirectory '%DST%' -WindowStyle Minimized -RedirectStandardOutput '%DST%\putte-start.log' -RedirectStandardError '%DST%\putte-start.log'; Start-Sleep -Seconds 8; if (Up $lan) { Write-Host 'LAN OK after restart: https://192.168.86.215:8770' } else { Write-Host 'LAN still FAIL after restart' } } } else { Write-Host 'nothing on 8770 - starting Putte'; Start-Process -FilePath $PYEXE -ArgumentList 'kastrup.py' -WorkingDirectory '%DST%' -WindowStyle Minimized -RedirectStandardOutput '%DST%\putte-start.log' -RedirectStandardError '%DST%\putte-start.log'; Start-Sleep -Seconds 8; if (Up $lan) { Write-Host 'LAN OK: https://192.168.86.215:8770' } else { Write-Host 'LAN FAIL after start' } }; if (-not (Up 'https://127.0.0.1:8770/api/state')) { Write-Host '--- putte-start.log tail (why Putte did not start) ---'; if (Test-Path '%DST%\putte-start.log') { Get-Content '%DST%\putte-start.log' -Tail 30 } else { Write-Host '(no log written - python never launched)' } }"
:: --- check LAN reachability ---
powershell -NoProfile -ExecutionPolicy Bypass -Command "try { Invoke-WebRequest -Uri 'https://192.168.86.215:8770/api/state' -SkipCertificateCheck -TimeoutSec 6 | Out-Null; Write-Host 'LAN OK: https://192.168.86.215:8770 answers' } catch { Write-Host 'LAN FAIL: https://192.168.86.215:8770 does not answer - check the firewall rule for port 8770 and that Putte is running (v1.21+ binds 0.0.0.0)' }"
echo.
echo Done. Putte updates itself from GitHub every day at 08:00.
pause
