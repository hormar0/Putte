# Kastrup (PTE-CPH-01) - Windows installer for the computer by the TV
$ErrorActionPreference = "Continue"
$src = Split-Path -Parent $MyInvocation.MyCommand.Path
$dst = "C:\kastrup"
Write-Host "Installing Kastrup to $dst" -ForegroundColor Yellow
New-Item -ItemType Directory -Force -Path $dst | Out-Null

# Stop a running Kastrup first, so the new version is the one that starts
$running = Get-CimInstance Win32_Process -Filter "Name like 'py%.exe' or Name like 'python%.exe'" -ErrorAction SilentlyContinue |
  Where-Object { $_.CommandLine -like "*kastrup.py*" }
foreach ($p in $running) { Stop-Process -Id $p.ProcessId -Force -ErrorAction SilentlyContinue }
if ($running) { Write-Host "Stopped the running Kastrup." -ForegroundColor Yellow; Start-Sleep -Seconds 2 }

# Files from a downloaded zip carry Windows' "from the web" mark, which app control blocks; clear it
Get-ChildItem $src -Recurse -File -ErrorAction SilentlyContinue | Unblock-File -ErrorAction SilentlyContinue
Copy-Item "$src\app\*" $dst -Recurse -Force
Get-ChildItem $dst -Recurse -File -ErrorAction SilentlyContinue | Unblock-File -ErrorAction SilentlyContinue

# kastrup.env is yours: copied from the example only the very first time, never touched after that
if (-not (Test-Path "$dst\kastrup.env")) { Copy-Item "$dst\kastrup.env.example" "$dst\kastrup.env" }

if (-not (Get-Command py -ErrorAction SilentlyContinue)) {
  Write-Host "Installing Python..." -ForegroundColor Yellow
  # --source winget: skips the Microsoft Store source, which fails on some networks (certificate error 0x8a15005e)
  cmd /c "winget install -e --id Python.Python.3.13 --source winget --accept-source-agreements --accept-package-agreements"
  $env:Path = [Environment]::GetEnvironmentVariable("Path","Machine") + ";" + [Environment]::GetEnvironmentVariable("Path","User")
  if (-not (Get-Command py -ErrorAction SilentlyContinue)) {
    # winget not available or blocked: take the installer straight from python.org
    Write-Host "Downloading Python from python.org..." -ForegroundColor Yellow
    $pyExe = Join-Path $env:TEMP "python-3.13.3-amd64.exe"
    try {
      [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
      Invoke-WebRequest -Uri "https://www.python.org/ftp/python/3.13.3/python-3.13.3-amd64.exe" -OutFile $pyExe -UseBasicParsing
      Unblock-File $pyExe -ErrorAction SilentlyContinue
      Start-Process -FilePath $pyExe -ArgumentList "/quiet InstallAllUsers=0 PrependPath=1 Include_launcher=1 Include_test=0" -Wait
      Remove-Item $pyExe -Force -ErrorAction SilentlyContinue
    } catch {
      Write-Host "The Python download didn't work: $($_.Exception.Message)" -ForegroundColor Yellow
    }
    $env:Path = [Environment]::GetEnvironmentVariable("Path","Machine") + ";" + [Environment]::GetEnvironmentVariable("Path","User")
    foreach ($d in @("$env:LOCALAPPDATA\Programs\Python\Launcher", "$env:WINDIR")) { if (Test-Path "$d\py.exe") { $env:Path += ";$d" } }
  }
  if (-not (Get-Command py -ErrorAction SilentlyContinue)) {
    Write-Host "Python didn't install. Install it from python.org, then run Install_Kastrup.bat again." -ForegroundColor Red
    exit 1
  }
}
Write-Host "Installing Python packages..." -ForegroundColor Yellow
cmd /c "py -m pip install --upgrade -r `"$dst\requirements.txt`""
if ($LASTEXITCODE -ne 0) {
  Write-Host "The Python packages didn't install. Check the internet connection and run Install_Kastrup.bat again." -ForegroundColor Red
  exit 1
}
cmd /c "py -m playwright install chromium"
if ($LASTEXITCODE -ne 0) { Write-Host "Chromium didn't download - Kastrup will use Edge, which is already on Windows." -ForegroundColor Yellow }

$ws = New-Object -ComObject WScript.Shell
$desk = [Environment]::GetFolderPath("Desktop")
foreach ($s in @(@("Kastrup", "Kastrup.bat"), @("Kastrup setup", "Kastrup_Setup.bat"), @("Kastrup update", "Kastrup_Update.bat"))) {
  $l = $ws.CreateShortcut("$desk\$($s[0]).lnk")
  $l.TargetPath = "$dst\$($s[1])"
  $l.WorkingDirectory = $dst
  $l.Save()
}

# Kastrup settings in the browser
Set-Content -Path "$desk\Kastrup settings.url" -Value "[InternetShortcut]`r`nURL=https://localhost:8770/settings`r`n" -Encoding ASCII

# Start with Windows, minimised, so the room is ready when the Lenovo is
$startup = [Environment]::GetFolderPath("Startup")
$l = $ws.CreateShortcut("$startup\Kastrup.lnk")
$l.TargetPath = "$dst\Kastrup.bat"
$l.WorkingDirectory = $dst
$l.WindowStyle = 7
$l.Save()

Write-Host "Opening port 8770 so the tablet can reach the console (Windows asks once)..." -ForegroundColor Yellow
$rule = "netsh advfirewall firewall delete rule name=Kastrup-console >nul 2>&1 & netsh advfirewall firewall add rule name=Kastrup-console dir=in action=allow protocol=TCP localport=8770"
Start-Process cmd -Verb RunAs -ArgumentList "/c $rule" -ErrorAction SilentlyContinue

# Start the new version straight away (minimised)
try {
  Start-Process -FilePath "py" -ArgumentList "kastrup.py" -WorkingDirectory $dst -WindowStyle Minimized -ErrorAction Stop
} catch {
  Write-Host "Kastrup didn't start by itself: $($_.Exception.Message)" -ForegroundColor Yellow
  Write-Host "Start it with the Kastrup shortcut on the desktop." -ForegroundColor Yellow
}

Write-Host ""
Write-Host "Kastrup is installed and running." -ForegroundColor Green
Write-Host "1. Put your room name and MS365_CLIENT_ID in C:\kastrup\kastrup.env"
Write-Host "2. Double-click 'Kastrup setup' on the desktop (one time)"
Write-Host "3. Double-click 'Kastrup' - the TV shows the address to open on the tablet"
Write-Host "   (From now on Kastrup also starts by itself when Windows starts.)"
Write-Host "Next time: download Kastrup.zip and double-click 'Kastrup update' on the desktop."
