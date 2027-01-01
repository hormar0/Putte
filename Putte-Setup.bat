: --- v9: calendar dump via curl ALWAYS runs (plain curl when no PIN; server with empty PIN accepts it) ---
echo --- calendar (v7 curl) --- >> "%RPT%"
if not "%PIN%"=="" (curl -k -s -m 12 -H "X-Putte-Pin: %PIN%" https://127.0.0.1:8770/api/meetings -o "%USERPROFILE%\Downloads\putte-cal-meetings.json" 2>>"%RPT%") else (curl -k -s -m 12 https://127.0.0.1:8770/api/meetings -o "%USERPROFILE%\Downloads\putte-cal-meetings.json" 2>>"%RPT%")
if exist "%USERPROFILE%\Downloads\putte-cal-meetings.json" (powershell -NoProfile -Command "$j=Get-Content -Raw ($env:USERPROFILE + '\Downloads\putte-cal-meetings.json') | ConvertFrom-Json; Write-Output ('CAL source=' + $j.source + ' ok=' + $j.ok + ' items=' + @($j.items).Count); $today=(Get-Date).Date; $n=0; foreach ($it in @($j.items)) { $ds=[datetime]$it.start; if ($ds.Date -eq $today) { $n++; Write-Output ('TODAY ' + $ds.ToString('HH:mm') + '-' + ([datetime]$it.end).ToString('HH:mm') + ' | ' + $it.title + ' | join=' + $it.joinUrl) } }; Write-Output ('TODAY count=' + $n); Write-Output '--- all items (first 25) ---'; @($j.items) | Select-Object -First 25 | ForEach-Object { Write-Output (([datetime]$_.start).ToString('yyyy-MM-dd HH:mm') + ' - ' + ([datetime]$_.end).ToString('HH:mm') + ' | ' + $_.title) }" >> "%RPT%" 2>&1) else (echo putte-cal-meetings.json MISSING - /api/meetings not answering >> "%RPT%")

@echo off
:: Putte-Setup.bat v9 - SELF-CONTAINED installer + doctor for Putte (ex-Kastrup) on the bar PC.
:: Double-click, confirm the UAC prompt, wait for "Done", press any key.
:: v4 fixes the v3 crash ($pid is a read-only PS variable -> server block aborted before starting):
::     - renames it to $procid and wraps the whole server block in try/catch so the report always completes
::     - deterministic: kills ALL listeners on :8770, starts ONE instance via Putte-Run.bat (log = stdout+stderr)
::     - forces KASTRUP_MODE=bar / KASTRUP_HTTP=0 in kastrup.env (console mode or HTTP makes the https:// URL fail)
::     - probes http AND https on localhost + LAN, reports status + <title>, installs the self-signed cert into
::       Trusted Root so Edge stops showing the warning, and creates a "Putte TV.url" desktop shortcut with the
::       scheme that actually answers.
:: Everything is logged to %USERPROFILE%\Downloads\putte-report.txt (readable from the chat).
:: v5 fixes (Dec 6, 2026): Windows PowerShell 5.1 has NO parameter, so every https probe
::   failed and the bat wrongly printed SERVER DID NOT COME UP while netstat showed LISTENING. v5 instead sets a
::   trust-all TLS callback (5.1-compatible) before probing. It also fixes the cert install (.Replace(char,'')
::   crashed with 'Cannot convert argument newChar' -> now a -replace regex) and dumps /api/meetings (with a
::   TODAY summary) plus kastrup.log calendar lines into the report, to verify the calendar function.
:: v6 (Dec 6, 2026, after the v1.30/v1.31 pushes): the console now also prints the deployed commit message and
::   the VERSION line next to the git commit, so the PowerShell view shows exactly which page version was
::   installed. The liveness probe also tries the plain console page / (no PIN needed) so a slow /api/* cannot
::   cause a false SERVER DID NOT COME UP, and the calendar dump (putte-cal-meetings.json + CAL/TODAY lines)
::   runs ALWAYS, not only when the probe succeeds.
: v7 (Dec 6, 2026): ticker fix - Yahoo v7 401s without cookie+crumb (server log proved it), so kastrup.py now uses cookie+crumb with a Stooq+Frankfurter fallback; this bat adds a curl-based ticker probe (putte-ticker.json + TICKER lines) and a netstat fallback so a slow HTTP probe cannot print a false SERVER DID NOT COME UP.
: v8 (Dec 6, 2026): PIN extraction broadened to any *PIN* line in kastrup.env (non-numeric allowed) so the curl ticker/calendar probes actually run.
setlocal EnableExtensions EnableDelayedExpansion
title Putte install (self-contained) v6
set "RPT=%USERPROFILE%\Downloads\putte-report.txt"
> "%RPT%" echo === Putte setup report %DATE% %TIME% ===
echo Report will be written to %RPT%

:: --- run as administrator (firewall + scheduled task + cert install) ---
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
"%GIT%" -C "%SRC%" log -1 --oneline

:: --- install over C:\kastrup (kastrup.env, tokens and logs are kept) ---
if not exist "%DST%" mkdir "%DST%"
xcopy "%SRC%\app\*" "%DST%\" /E /Y /Q >nul
echo Deployed to %DST% - version: & echo Deployed to %DST% >> "%RPT%"
findstr /C:"VERSION = " "%DST%\kastrup.py" >> "%RPT%" 2>&1
echo Page VERSION - this becomes the v-tag on the TV page: & findstr /C:"VERSION = " "%DST%\kastrup.py"
if not exist "%DST%\kastrup.env" copy /Y "%DST%\kastrup.env.example" "%DST%\kastrup.env" >nul

:: --- decode the icon files (they travel as .b64 text inside git) ---
powershell -NoProfile -ExecutionPolicy Bypass -Command "Get-ChildItem '%DST%\static\*.b64' -ErrorAction SilentlyContinue | ForEach-Object { $n = $_.Name.Substring(0, $_.Name.Length - 4); [IO.File]::WriteAllBytes('%DST%\static\' + $n, [Convert]::FromBase64String((Get-Content $_.FullName -Raw))); Write-Output ('Decoded ' + $n) }" >> "%RPT%" 2>&1

:: --- shortcuts with the Putte icon (desktop + Startup); remove old Kastrup shortcuts ---
del "%USERPROFILE%\Desktop\Kastrup.lnk" "%USERPROFILE%\Desktop\Kastrup setup.lnk" "%USERPROFILE%\Desktop\Kastrup update.lnk" "%USERPROFILE%\Desktop\Kastrup settings.url" >nul 2>&1
powershell -NoProfile -ExecutionPolicy Bypass -Command "$ws = New-Object -ComObject WScript.Shell; $d = [Environment]::GetFolderPath('Desktop'); $ico = '%DST%\static\putte-icon.ico,0'; foreach ($s in @(@('Putte','Kastrup.bat'), @('Putte setup','Kastrup_Setup.bat'), @('Putte update','Kastrup_Update.bat'))) { $l = $ws.CreateShortcut($d + '\' + $s[0] + '.lnk'); $l.TargetPath = '%DST%\' + $s[1]; $l.WorkingDirectory = '%DST%'; $l.IconLocation = $ico; $l.Save() }; $l = $ws.CreateShortcut([Environment]::GetFolderPath('Startup') + '\Putte.lnk'); $l.TargetPath = '%DST%\Kastrup.bat'; $l.WorkingDirectory = '%DST%'; $l.WindowStyle = 7; $l.IconLocation = $ico; $l.Save(); Write-Output 'Shortcuts created with the Putte icon.'" >> "%RPT%" 2>&1

:: --- firewall rule + daily auto-update at 08:00 ---
netsh advfirewall firewall delete rule name=Putte-console >nul 2>&1
netsh advfirewall firewall add rule name=Putte-console dir=in action=allow protocol=TCP localport=8770 profile=any >nul
echo --- firewall rule Putte-console --- >> "%RPT%"
netsh advfirewall firewall show rule name=Putte-console >> "%RPT%" 2>&1
schtasks /Create /TN "Putte daily update" /TR "powershell -NoProfile -ExecutionPolicy Bypass -File C:\putte-src\update-putte.ps1" /SC DAILY /ST 08:00 /F >nul 2>&1
echo --- network profile --- >> "%RPT%"
powershell -NoProfile -Command "Get-NetConnectionProfile | Format-List Name,InterfaceAlias,NetworkCategory" >> "%RPT%" 2>&1

:: --- find a working Python: PATH, install dirs, winget, then portable python.org zip ---
echo Looking for Python...
echo --- python --- >> "%RPT%"
powershell -NoProfile -ExecutionPolicy Bypass -Command "$PY=$null; $c=@(); foreach ($c0 in @('py','python','python3')) { try { $s=(Get-Command $c0 -ErrorAction Stop).Source; if ($s -notmatch 'WindowsApps') { $c+=$s } } catch {} }; foreach ($d in @((Join-Path $env:LOCALAPPDATA 'Programs\Python'),'C:\',"$env:ProgramFiles",'C:\Program Files (x86)')) { if (Test-Path $d) { Get-ChildItem -LiteralPath $d -Directory -Filter 'Python3*' -ErrorAction SilentlyContinue | ForEach-Object { $p=Join-Path $_.FullName 'python.exe'; if (Test-Path $p) { $c+=$p } } } }; foreach ($p in @('C:\kastrup\bin\python.exe','C:\kastrup\app\bin\python.exe')) { if (Test-Path $p) { $c+=$p } }; if ($c.Count -gt 0) { $PY=$c[0] }; if (-not $PY) { Write-Output 'No Python on PATH - trying winget install of Python 3.13...'; winget install -e --id Python.Python.3.13 --source winget --accept-source-agreements --accept-package-agreements | Out-Null; Start-Sleep -Seconds 2; foreach ($c0 in @('py','python')) { try { $s=(Get-Command $c0 -ErrorAction Stop).Source; if ($s -notmatch 'WindowsApps') { $PY=$s; break } } catch {} }; if (-not $PY) { $pd=Join-Path $env:LOCALAPPDATA 'Programs\Python'; if (Test-Path $pd) { Get-ChildItem -LiteralPath $pd -Directory -Filter 'Python3*' -ErrorAction SilentlyContinue | ForEach-Object { $p=Join-Path $_.FullName 'python.exe'; if ((Test-Path $p) -and (-not $PY)) { $PY=$p } } } } }; if (-not $PY) { Write-Output 'winget gave no Python - downloading portable Python 3.13.1 from python.org...'; try { $zip='C:\kastrup\py-embed.zip'; Invoke-WebRequest -Uri 'https://www.python.org/ftp/python/3.13.1/python-3.13.1-embed-amd64.zip' -OutFile $zip -TimeoutSec 180; $dst='C:\kastrup\py-embed'; if (Test-Path $dst) { Remove-Item $dst -Recurse -Force }; Expand-Archive -LiteralPath $zip -DestinationPath $dst -Force; $p=Join-Path $dst 'python.exe'; if (Test-Path $p) { $PY=$p } } catch { Write-Output ('portable download failed: ' + $_.Exception.Message) } }; if (-not $PY) { Write-Output 'STILL NO PYTHON - give up'; exit 1 }; $PY | Out-File -FilePath 'C:\kastrup\python-path.txt' -Encoding ascii; Write-Output ('Using python: ' + $PY); & $PY --version; & $PY -c 'import cryptography; print(42)' 2>&1" >> "%RPT%" 2>&1
if not exist "%DST%\python-path.txt" ( echo Setup stopped: no Python available on this PC. & echo NO PYTHON >> "%RPT%" & pause & exit /b 1 )
set /p PYEXE=<"%DST%\python-path.txt"
echo Python: %PYEXE%
echo Python: %PYEXE% >> "%RPT%"

:: --- write a tiny runner so the server log gets stdout AND stderr ---
> "%DST%\Putte-Run.bat" echo @"%PYEXE%" kastrup.py ^> putte-start.log 2^>^&1

:: --- python packages (best effort - the web server needs only the standard library) ---
"%PYEXE%" -m pip install --upgrade -r "%DST%\requirements.txt" >nul 2>&1 || echo pip: skipped or failed - the server itself needs only the standard library

:: --- force the bar PC to be the bar: KASTRUP_MODE=bar, KASTRUP_HTTP=0 ---
echo Checking kastrup.env mode...
echo --- kastrup.env (mode/port/http/bar-url before) --- >> "%RPT%"
powershell -NoProfile -ExecutionPolicy Bypass -Command "$envf='C:\kastrup\kastrup.env'; if (Test-Path $envf) { Select-String -Path $envf -Pattern 'KASTRUP_MODE','KASTRUP_PORT','KASTRUP_HTTP','KASTRUP_BAR_URL' | ForEach-Object { Write-Output $_.Line } } else { Write-Output '(no kastrup.env)' }" >> "%RPT%" 2>&1
powershell -NoProfile -ExecutionPolicy Bypass -Command "$envf='C:\kastrup\kastrup.env'; if (Test-Path $envf) { $lines=Get-Content $envf; $out=@(); $mf=$false; $hf=$false; foreach ($l in $lines) { if ($l -match '^ *KASTRUP_MODE *=') { $out += 'KASTRUP_MODE=bar'; $mf=$true } elseif ($l -match '^ *KASTRUP_HTTP *=') { $out += 'KASTRUP_HTTP=0'; $hf=$true } else { $out += $l } }; if (-not $mf) { $out += 'KASTRUP_MODE=bar' }; if (-not $hf) { $out += 'KASTRUP_HTTP=0' }; $out | Set-Content -Path $envf -Encoding ASCII; Write-Output 'kastrup.env now forces KASTRUP_MODE=bar and KASTRUP_HTTP=0 (this PC must serve https itself)' } else { Write-Output '(no kastrup.env to fix)' }" >> "%RPT%" 2>&1

:: --- kill ALL listeners on 8770, start ONE clean instance, probe http+https on localhost + LAN ---
echo Starting the server...
echo --- server --- >> "%RPT%"
powershell -NoProfile -ExecutionPolicy Bypass -Command "try { [System.Net.ServicePointManager]::ServerCertificateValidationCallback = { $true }; $hd=@{}; if (Test-Path 'C:\kastrup\kastrup.env') { $m=Select-String -Path 'C:\kastrup\kastrup.env' -Pattern 'KASTRUP_PIN' | Select-Object -First 1; if ($m) { $v=$m.Line -replace '.*=',''; $v=$v.Trim().Replace([string][char]34,'').Trim(); if ($v -match '^[0-9]+$') { $hd['X-Putte-Pin']=$v } } }; function Up($u) { try { Invoke-WebRequest -Uri $u -Headers $hd -TimeoutSec 4 | Out-Null; return $true } catch { return $false } }; function Probe($u) { try { $r=Invoke-WebRequest -Uri $u -Headers $hd -TimeoutSec 5; $t=''; if ($r.Content -match '<title>([^<]*)</title>') { $t=$Matches[1] }; return ('HTTP ' + $r.StatusCode + ' title=' + $t) } catch { return ('FAIL: ' + $_.Exception.Message) } }; Write-Output '--- killing all listeners on :8770 ---'; netstat -ano | Select-String ':8770' | Select-String 'LISTENING' | ForEach-Object { $procid=($_.ToString() -split ' +')[-1]; if ($procid -match '^[0-9]+$') { Write-Output ('killing PID ' + $procid); taskkill /PID $procid /F 2>$null | Out-Null } }; Start-Sleep -Seconds 2; Start-Process -FilePath 'C:\kastrup\Putte-Run.bat' -WorkingDirectory 'C:\kastrup' -WindowStyle Minimized; Write-Output 'Started ONE Putte instance via Putte-Run.bat - log: C:\kastrup\putte-start.log'; $up=$false; for ($i=0; $i -lt 20; $i++) { if ((Up 'https://127.0.0.1:8770/') -or (Up 'http://127.0.0.1:8770/') -or (Up 'https://127.0.0.1:8770/api/state') -or (Up 'http://127.0.0.1:8770/api/state')) { $up=$true; break }; Start-Sleep -Seconds 2 }; if (-not $up) { if (netstat -ano | Select-String ':8770' | Select-String 'LISTENING') { $up=$true; Write-Output 'netstat LISTENING on :8770 - treating server as UP' } }; if (-not $up) { Write-Output 'SERVER DID NOT COME UP - putte-start.log tail:'; if (Test-Path 'C:\kastrup\putte-start.log') { Get-Content 'C:\kastrup\putte-start.log' -Tail 30 } else { Write-Output '(no log file - Putte-Run.bat never ran)' } } else { Write-Output 'Localhost UP'; Write-Output ('probe https://127.0.0.1:8770/      -> ' + (Probe 'https://127.0.0.1:8770/')); Write-Output ('probe http://127.0.0.1:8770/       -> ' + (Probe 'http://127.0.0.1:8770/')); Write-Output ('probe https://192.168.86.215:8770/ -> ' + (Probe 'https://192.168.86.215:8770/')); Write-Output ('probe http://192.168.86.215:8770/  -> ' + (Probe 'http://192.168.86.215:8770/')); $scheme='https'; if (-not (Up 'https://192.168.86.215:8770/api/state')) { if (Up 'http://192.168.86.215:8770/api/state') { $scheme='http' } }; Write-Output ('LAN scheme that answers: ' + $scheme); try { $r=Invoke-WebRequest -Uri ($scheme + '://192.168.86.215:8770/api/state') -Headers $hd -TimeoutSec 5; Write-Output ('LAN /api/state: ' + $r.Content) } catch { Write-Output ('LAN /api/state failed: ' + $_.Exception.Message) }; try { $mw=Invoke-WebRequest -Uri 'https://127.0.0.1:8770/api/meetings' -Headers $hd -TimeoutSec 10; [IO.File]::WriteAllText(($env:USERPROFILE + '\Downloads\putte-cal-meetings.json'), $mw.Content); $j=$mw.Content | ConvertFrom-Json; Write-Output ('CAL source=' + $j.source + ' ok=' + $j.ok + ' total items=' + @($j.items).Count); $today=(Get-Date).Date; $n=0; foreach ($it in @($j.items)) { $ds=[datetime]$it.start; if ($ds.Date -eq $today) { $n++; Write-Output ('TODAY ' + $ds.ToString('HH:mm') + '-' + ([datetime]$it.end).ToString('HH:mm') + ' | ' + $it.title + ' | join=' + $it.joinUrl) } }; Write-Output ('TODAY count=' + $n); Write-Output '--- all items (first 25) ---'; @($j.items) | Select-Object -First 25 | ForEach-Object { Write-Output (([datetime]$_.start).ToString('yyyy-MM-dd HH:mm') + ' - ' + ([datetime]$_.end).ToString('HH:mm') + ' | ' + $_.title) } } catch { Write-Output ('CAL check failed: ' + $_.Exception.Message) }; if ($scheme -eq 'https') { Write-Output 'LAN OK (https://192.168.86.215:8770)' } else { Write-Output 'LAN answers on http only - https failed (check cert/cryptography above)' }; try { $d=[Environment]::GetFolderPath('Desktop'); [IO.File]::WriteAllText($d + '\Putte TV.url', '[InternetShortcut]' + [char]13 + [char]10 + 'URL=' + $scheme + '://192.168.86.215:8770/' + [char]13 + [char]10 + 'IconFile=C:\kastrup\static\putte-icon.ico' + [char]13 + [char]10 + 'IconIndex=0' + [char]13 + [char]10, [Text.Encoding]::ASCII); Write-Output ('Created desktop shortcut Putte TV.url -> ' + $scheme + '://192.168.86.215:8770/') } catch { Write-Output ('shortcut failed: ' + $_.Exception.Message) } }; Write-Output '--- putte-start.log (first 40 lines) ---'; if (Test-Path 'C:\kastrup\putte-start.log') { Get-Content 'C:\kastrup\putte-start.log' -TotalCount 40 } else { Write-Output '(no log)' }; Write-Output '--- python processes ---'; Get-CimInstance Win32_Process | Where-Object { $_.Name -like '*python*' } | ForEach-Object { Write-Output ($_.ProcessId.ToString() + '  ' + $_.CommandLine) } } catch { Write-Output ('SERVER BLOCK ERROR: ' + $_.Exception.Message) }" >> "%RPT%" 2>&1
: --- v7: read PIN from kastrup.env, then probe /api/ticker and /api/state with curl (writes putte-ticker.json) ---
set "PIN="
powershell -NoProfile -Command "$m=Select-String -Path 'C:\kastrup\kastrup.env' -Pattern 'PIN' | Select-Object -Last 1; if ($m) { $v=$m.Line -replace '.*=',''; $v=$v.Trim().Replace([string][char]34,''); if ($v) { Write-Output $v } }" > "%TEMP%\putte-pin.txt" 2>nul
set /p PIN=<"%TEMP%\putte-pin.txt"
echo --- ticker (server-side /api/ticker via curl) --- >> "%RPT%"
if not "%PIN%"=="" (curl -k -s -m 12 -H "X-Putte-Pin: %PIN%" https://127.0.0.1:8770/api/ticker -o "%USERPROFILE%\Downloads\putte-ticker.json" 2>>"%RPT%") else (curl -k -s -m 12 https://127.0.0.1:8770/api/ticker -o "%USERPROFILE%\Downloads\putte-ticker.json" 2>>"%RPT%")
if exist "%USERPROFILE%\Downloads\putte-ticker.json" (type "%USERPROFILE%\Downloads\putte-ticker.json" >> "%RPT%") else (echo putte-ticker.json MISSING - /api/ticker not answering >> "%RPT%")
if not "%PIN%"=="" (curl -k -s -m 8 -H "X-Putte-Pin: %PIN%" https://127.0.0.1:8770/api/state >> "%RPT%" 2>&1)

:: --- calendar dump ALWAYS runs (v6): putte-cal-meetings.json + CAL/TODAY lines, https or http ---
echo Dumping calendar for verification...
echo --- calendar (always) --- >> "%RPT%"
powershell -NoProfile -ExecutionPolicy Bypass -Command "try { [System.Net.ServicePointManager]::ServerCertificateValidationCallback = { $true }; $hd=@{}; if (Test-Path 'C:\kastrup\kastrup.env') { $m=Select-String -Path 'C:\kastrup\kastrup.env' -Pattern 'KASTRUP_PIN' | Select-Object -First 1; if ($m) { $v=$m.Line -replace '.*=',''; $v=$v.Trim().Replace([string][char]34,'').Trim(); if ($v -match '^[0-9]+
:: --- install the self-signed cert into Trusted Root so Edge stops warning ---
echo Installing the self-signed cert into the local Trusted Root store...
echo --- cert install --- >> "%RPT%"
powershell -NoProfile -ExecutionPolicy Bypass -Command "if (Test-Path 'C:\kastrup\data\kastrup-cert.pem') { try { $pem=Get-Content 'C:\kastrup\data\kastrup-cert.pem' -Raw; $b64=($pem -replace '-----BEGIN CERTIFICATE-----','' -replace '-----END CERTIFICATE-----','' -replace '\s',''); $der=[Convert]::FromBase64String($b64); $cer='C:\kastrup\data\kastrup-cert.cer'; [IO.File]::WriteAllBytes($cer,$der); certutil -addstore -f Root $cer | Out-Null; Write-Output 'Self-signed cert installed into Trusted Root - Edge should open the page without a warning now' } catch { Write-Output ('cert install failed: ' + $_.Exception.Message) } } else { Write-Output 'no cert file - the server is probably running on plain http' }" >> "%RPT%" 2>&1

:: --- diagnostics into Downloads (readable from the chat) ---
if exist "%DST%\putte-start.log" copy /Y "%DST%\putte-start.log" "%USERPROFILE%\Downloads\putte-start.log" >nul 2>&1
( netstat -ano | findstr :8770 ) > "%USERPROFILE%\Downloads\putte-netstat.txt" 2>&1
echo --- netstat 8770 --- >> "%RPT%"
netstat -ano | findstr :8770 >> "%RPT%" 2>&1
echo --- kastrup.env ICS host (secret path hidden) --- >> "%RPT%"
powershell -NoProfile -ExecutionPolicy Bypass -Command "if (Test-Path 'C:\kastrup\kastrup.env') { $m=Select-String -Path 'C:\kastrup\kastrup.env' -Pattern 'KASTRUP_ICS_URL' | Select-Object -First 1; if ($m) { $u=$m.Line -replace '.*=',''; $u=$u.Trim().Trim([char]34); $h=[regex]::Match($u,'^https?://[^/]+'); Write-Output ('KASTRUP_ICS_URL host=' + $h.Value) } }" >> "%RPT%" 2>&1
echo --- kastrup.log calendar lines (last 30) --- >> "%RPT%"
powershell -NoProfile -ExecutionPolicy Bypass -Command "if (Test-Path 'C:\kastrup\kastrup.log') { Select-String -Path 'C:\kastrup\kastrup.log' -Pattern 'calendar','ics','meeting','outlook' | Select-Object -Last 30 | ForEach-Object { Write-Output $_.Line } } else { Write-Output '(no kastrup.log)' }" >> "%RPT%" 2>&1

echo.
echo Done. Full report: %RPT%
echo === SUMMARY === >> "%RPT%"
echo Done >> "%RPT%"
echo On the PC (shown on the TV over HDMI) open the desktop shortcut "Putte TV.url" or https://192.168.86.215:8770
pause
) { $hd['X-Putte-Pin']=$v } } }; $mw=$null; $u=$null; foreach ($s in @('https://127.0.0.1:8770/api/meetings','http://127.0.0.1:8770/api/meetings')) { try { $mw=Invoke-WebRequest -Uri $s -Headers $hd -TimeoutSec 10; $u=$s; break } catch { } }; if (-not $u) { Write-Output 'CAL check failed: server not answering on 127.0.0.1:8770' } else { [IO.File]::WriteAllText(($env:USERPROFILE + '\Downloads\putte-cal-meetings.json'), $mw.Content); $j=$mw.Content | ConvertFrom-Json; Write-Output ('CAL via ' + $u); Write-Output ('CAL source=' + $j.source + ' ok=' + $j.ok + ' total items=' + @($j.items).Count); $today=(Get-Date).Date; $n=0; foreach ($it in @($j.items)) { $ds=[datetime]$it.start; if ($ds.Date -eq $today) { $n++; Write-Output ('TODAY ' + $ds.ToString('HH:mm') + '-' + ([datetime]$it.end).ToString('HH:mm') + ' | ' + $it.title + ' | join=' + $it.joinUrl) } }; Write-Output ('TODAY count=' + $n); Write-Output '--- all items (first 25) ---'; @($j.items) | Select-Object -First 25 | ForEach-Object { Write-Output (([datetime]$_.start).ToString('yyyy-MM-dd HH:mm') + ' - ' + ([datetime]$_.end).ToString('HH:mm') + ' | ' + $_.title) } } } catch { Write-Output ('CAL check failed: ' + $_.Exception.Message) }" >> "%RPT%" 2>&1
echo Calendar JSON written to Downloads as putte-cal-meetings.json when the server answered

:: --- install the self-signed cert into Trusted Root so Edge stops warning ---
echo Installing the self-signed cert into the local Trusted Root store...
echo --- cert install --- >> "%RPT%"
powershell -NoProfile -ExecutionPolicy Bypass -Command "if (Test-Path 'C:\kastrup\data\kastrup-cert.pem') { try { $pem=Get-Content 'C:\kastrup\data\kastrup-cert.pem' -Raw; $b64=($pem -replace '-----BEGIN CERTIFICATE-----','' -replace '-----END CERTIFICATE-----','' -replace '\s',''); $der=[Convert]::FromBase64String($b64); $cer='C:\kastrup\data\kastrup-cert.cer'; [IO.File]::WriteAllBytes($cer,$der); certutil -addstore -f Root $cer | Out-Null; Write-Output 'Self-signed cert installed into Trusted Root - Edge should open the page without a warning now' } catch { Write-Output ('cert install failed: ' + $_.Exception.Message) } } else { Write-Output 'no cert file - the server is probably running on plain http' }" >> "%RPT%" 2>&1

:: --- diagnostics into Downloads (readable from the chat) ---
if exist "%DST%\putte-start.log" copy /Y "%DST%\putte-start.log" "%USERPROFILE%\Downloads\putte-start.log" >nul 2>&1
( netstat -ano | findstr :8770 ) > "%USERPROFILE%\Downloads\putte-netstat.txt" 2>&1
echo --- netstat 8770 --- >> "%RPT%"
netstat -ano | findstr :8770 >> "%RPT%" 2>&1
echo --- kastrup.env ICS host (secret path hidden) --- >> "%RPT%"
powershell -NoProfile -ExecutionPolicy Bypass -Command "if (Test-Path 'C:\kastrup\kastrup.env') { $m=Select-String -Path 'C:\kastrup\kastrup.env' -Pattern 'KASTRUP_ICS_URL' | Select-Object -First 1; if ($m) { $u=$m.Line -replace '.*=',''; $u=$u.Trim().Trim([char]34); $h=[regex]::Match($u,'^https?://[^/]+'); Write-Output ('KASTRUP_ICS_URL host=' + $h.Value) } }" >> "%RPT%" 2>&1
echo --- kastrup.log calendar lines (last 30) --- >> "%RPT%"
powershell -NoProfile -ExecutionPolicy Bypass -Command "if (Test-Path 'C:\kastrup\kastrup.log') { Select-String -Path 'C:\kastrup\kastrup.log' -Pattern 'calendar','ics','meeting','outlook' | Select-Object -Last 30 | ForEach-Object { Write-Output $_.Line } } else { Write-Output '(no kastrup.log)' }" >> "%RPT%" 2>&1

echo.
echo Done. Full report: %RPT%
echo === SUMMARY === >> "%RPT%"
echo Done >> "%RPT%"
echo On the PC (shown on the TV over HDMI) open the desktop shortcut "Putte TV.url" or https://192.168.86.215:8770
pause
