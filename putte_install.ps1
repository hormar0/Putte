# Putte (PTE-CPH-01) - Windows installer for the computer by the TV
param([string]$InstallDir = "C:\putte")

$ErrorActionPreference = "Stop"
$src = Split-Path -Parent $MyInvocation.MyCommand.Path
$dst = $InstallDir

function Write-Step($msg) { Write-Host $msg -ForegroundColor Yellow }
function Write-Ok($msg)   { Write-Host $msg -ForegroundColor Green }
function Write-Warn($msg) { Write-Host $msg -ForegroundColor Yellow }
function Write-Fail($msg) { Write-Host $msg -ForegroundColor Red }

function Read-PutteEnvValue($path, $key, $default) {
  if (-not (Test-Path $path)) { return $default }
  foreach ($line in (Get-Content $path -ErrorAction SilentlyContinue)) {
    if ($line -match "^\s*$key\s*=\s*\"?([^\"#]+)\"?") { return $Matches[1].Trim() }
  }
  return $default
}

# ── Validate source before touching the destination ───────────────────────
$appSrc = Join-Path $src "app"
$mainPy = Join-Path $appSrc "putte.py"
if (-not (Test-Path $mainPy)) {
  Write-Fail "putte.py not found at $mainPy"
  Write-Fail "Extract the full Putte.zip first — the app/ folder must sit next to this script."
  exit 1
}

Write-Step "Installing Putte to $dst"
New-Item -ItemType Directory -Force -Path $dst | Out-Null

# ── Stop a running Putte (scoped, graceful first) ─────────────────────────
$running = Get-CimInstance Win32_Process -Filter "Name = 'python.exe' OR Name = 'pythonw.exe' OR Name = 'py.exe'" -ErrorAction SilentlyContinue |
  Where-Object { $_.CommandLine -like "*putte.py*" -and $_.CommandLine -like "*$dst*" }
foreach ($p in $running) {
  Write-Step "Stopping running Putte (PID $($p.ProcessId))..."
  try {
    $proc = Get-Process -Id $p.ProcessId -ErrorAction SilentlyContinue
    if ($proc) { $proc.CloseMainWindow() | Out-Null; Start-Sleep -Milliseconds 500 }
    if (-not $proc.HasExited) { Stop-Process -Id $p.ProcessId -Force -ErrorAction SilentlyContinue }
  } catch {
    Stop-Process -Id $p.ProcessId -Force -ErrorAction SilentlyContinue
  }
}
if ($running) { Start-Sleep -Seconds 2 }

# ── Unblock only the installer and app files (not the entire source tree) ─
Unblock-File -Path (Join-Path $src "putte_install.ps1") -ErrorAction SilentlyContinue
Get-ChildItem $appSrc -Recurse -File -ErrorAction SilentlyContinue | Unblock-File -ErrorAction SilentlyContinue

# ── Copy app files ────────────────────────────────────────────────────────
Copy-Item (Join-Path $appSrc "*") $dst -Recurse -Force
Get-ChildItem $dst -Recurse -File -ErrorAction SilentlyContinue | Unblock-File -ErrorAction SilentlyContinue

# ── Environment file: migrate kastrup.env, preserve existing putte.env ────
$envPath    = Join-Path $dst "putte.env"
$oldEnvPath = Join-Path $dst "kastrup.env"
$bakEnvPath = Join-Path $dst "kastrup.env.bak"
$examplePath = Join-Path $dst "putte.env.example"

if (-not (Test-Path $envPath)) {
  if (Test-Path $oldEnvPath) {
    Write-Step "Migrating kastrup.env -> putte.env (old file kept as kastrup.env.bak)"
    Copy-Item $oldEnvPath $envPath -Force
    Rename-Item $oldEnvPath "kastrup.env.bak" -Force
  } elseif (Test-Path $examplePath) {
    Copy-Item $examplePath $envPath
    Write-Step "Seeded fresh putte.env from putte.env.example"
  } else {
    Write-Warn "Neither putte.env, kastrup.env, nor putte.env.example found. Create $envPath manually."
  }
} elseif (Test-Path $oldEnvPath) {
  Write-Warn "Both putte.env and kastrup.env exist. Keeping putte.env; kastrup.env left untouched."
}

# ── Restrict NTFS ACLs on env files ───────────────────────────────────────
foreach ($f in @($envPath, $bakEnvPath)) {
  if (Test-Path $f) {
    $user = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
    cmd /c "icacls `"$f`" /inheritance:r /grant:r `"$user`":F `"SYSTEM`":F `"Administrators`":F" 2>$null
  }
}

# ── Detect Python ─────────────────────────────────────────────────────────
$pythonCmd = $null
if (Get-Command py -ErrorAction SilentlyContinue) { $pythonCmd = "py" }
elseif (Get-Command python -ErrorAction SilentlyContinue) { $pythonCmd = "python" }

if (-not $pythonCmd) {
  Write-Step "Installing Python via winget..."
  winget install -e --id Python.Python.3.13 --source winget --accept-source-agreements --accept-package-agreements
  if ($LASTEXITCODE -ne 0) {
    Write-Fail "winget could not install Python (exit $LASTEXITCODE)."
    Write-Fail "Install Python 3.11+ from https://python.org or the Microsoft Store,"
    Write-Fail "then run Install_Putte.bat again."
    exit 1
  }
  $env:Path = [Environment]::GetEnvironmentVariable("Path","Machine") + ";" + [Environment]::GetEnvironmentVariable("Path","User")
  if (Get-Command py -ErrorAction SilentlyContinue) { $pythonCmd = "py" }
  elseif (Get-Command python -ErrorAction SilentlyContinue) { $pythonCmd = "python" }
}

if (-not $pythonCmd) {
  Write-Fail "Python didn't install. Install it from python.org, then run Install_Putte.bat again."
  exit 1
}
Write-Ok "Using Python via: $pythonCmd"

# ── Virtual environment + dependencies ────────────────────────────────────
$venvDir = Join-Path $dst ".venv"
$venvPython = Join-Path $venvDir "Scripts\python.exe"

if (-not (Test-Path $venvPython)) {
  Write-Step "Creating virtual environment..."
  & $pythonCmd -m venv $venvDir
  if ($LASTEXITCODE -ne 0) { Write-Fail "Failed to create venv."; exit 1 }
}

$requirementsPath = Join-Path $dst "requirements.txt"
if (Test-Path $requirementsPath) {
  Write-Step "Installing Python packages..."
  & $venvPython -m pip install --upgrade -r $requirementsPath
  if ($LASTEXITCODE -ne 0) {
    Write-Fail "The Python packages didn't install. Check the internet connection and run Install_Putte.bat again."
    exit 1
  }
} else {
  Write-Warn "requirements.txt not found — skipping pip install."
}

Write-Step "Installing Playwright Chromium (falls back to Edge if this fails)..."
& $venvPython -m playwright install chromium
if ($LASTEXITCODE -ne 0) { Write-Warn "Chromium didn't download - Putte will use Edge, which is already on Windows." }

# ── Desktop shortcuts (only for .bat files that actually exist) ───────────
$ws = New-Object -ComObject WScript.Shell
$desk = [Environment]::GetFolderPath("Desktop")
foreach ($s in @(@("Putte", "Putte.bat"), @("Putte setup", "Putte_Setup.bat"), @("Putte update", "Putte_Update.bat"))) {
  $target = Join-Path $dst $s[1]
  if (Test-Path $target) {
    $l = $ws.CreateShortcut((Join-Path $desk "$($s[0]).lnk"))
    $l.TargetPath = $target
    $l.WorkingDirectory = $dst
    $l.Save()
  } else {
    Write-Warn "Skipping shortcut '$($s[0])' — $($s[1]) not found in $dst"
  }
}

# ── Settings URL (reads PUTTE_PORT from putte.env) ────────────────────────
$port = Read-PutteEnvValue $envPath "PUTTE_PORT" "8770"
$settingsUrl = Join-Path $desk "Putte settings.url"
# TODO: confirm http vs https against what putte.py actually binds on the Lenovo.
Set-Content -Path $settingsUrl -Value "[InternetShortcut]`r`nURL=https://localhost:$port/settings`r`n" -Encoding ASCII

# ── Start with Windows ────────────────────────────────────────────────────
# TODO: consider upgrading Startup\Putte.lnk to a Scheduled Task for crash restarts.
$startup = [Environment]::GetFolderPath("Startup")
$startupBat = Join-Path $dst "Putte.bat"
if (Test-Path $startupBat) {
  $l = $ws.CreateShortcut((Join-Path $startup "Putte.lnk"))
  $l.TargetPath = $startupBat
  $l.WorkingDirectory = $dst
  $l.WindowStyle = 7
  $l.Save()
} else {
  Write-Warn "Putte.bat not found — skipping startup shortcut."
}

# ── Firewall: restrict to Private profile + LocalSubnet ───────────────────
Write-Step "Opening port $port on Private networks / LocalSubnet only (UAC prompt)..."
$fwScript = @"
Remove-NetFirewallRule -DisplayName 'Putte-console' -ErrorAction SilentlyContinue
New-NetFirewallRule -DisplayName 'Putte-console' -Direction Inbound -Action Allow `
  -Protocol TCP -LocalPort $port -Profile Private -RemoteAddress LocalSubnet `
  -Description 'Putte meeting-room console (LAN only)'
"@
try {
  $elevated = Start-Process powershell -Verb RunAs -Wait -PassThru `
    -ArgumentList "-NoProfile","-Command",$fwScript -ErrorAction Stop
  if ($elevated.ExitCode -eq 0) {
    Write-Ok "Firewall rule created (Private profile, LocalSubnet only, port $port)."
  } else {
    Write-Warn "Firewall rule creation returned exit code $($elevated.ExitCode). The tablet may not reach the console."
  }
} catch {
  Write-Warn "Firewall rule was not created (UAC declined or error: $($_.Exception.Message))."
  Write-Warn "The tablet won't reach the console until port $port is allowed on Private networks."
}

# ── Start Putte and verify it answers ─────────────────────────────────────
$started = $false
try {
  Start-Process -FilePath $venvPython -ArgumentList "putte.py" -WorkingDirectory $dst -WindowStyle Minimized -ErrorAction Stop
  $started = $true
} catch {
  Write-Warn "Putte didn't start by itself: $($_.Exception.Message)"
}

$healthy = $false
if ($started) {
  Write-Step "Waiting for Putte to answer on port $port..."
  for ($i = 0; $i -lt 30; $i++) {
    Start-Sleep -Milliseconds 500
    try {
      $resp = Invoke-WebRequest -Uri "http://127.0.0.1:$port/api/ping" -TimeoutSec 2 -UseBasicParsing -ErrorAction Stop
      if ($resp.StatusCode -eq 200) { $healthy = $true; break }
    } catch { }
  }
}

Write-Host ""
if ($healthy) {
  Write-Ok "Putte is installed and running."
} elseif ($started) {
  Write-Warn "Putte started but hasn't answered on port $port yet. Check data\\run.log."
} else {
  Write-Warn "Putte is installed but didn't start. Use the Putte shortcut on the desktop."
}
Write-Host "1. Put your room name and MS365_CLIENT_ID in $envPath"
Write-Host "2. Double-click 'Putte setup' on the desktop (one time)"
Write-Host "3. Double-click 'Putte' - the TV shows the address to open on the tablet"
Write-Host "   (From now on Putte also starts by itself when Windows starts.)"
Write-Host "Next time: download Putte.zip and double-click 'Putte update' on the desktop."

if (-not $healthy) { exit 1 }
exit 0
