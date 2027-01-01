# setup-putte.ps1 - one-time setup: get Putte from GitHub, install it on this PC, make it
# start with Windows, and register a daily task that keeps it updated from the putte-news branch.
# Run as Administrator:
#   powershell -ExecutionPolicy Bypass -File setup-putte.ps1
$ErrorActionPreference = "Stop"
$src = "C:\putte-src"
$dst = "C:\kastrup"
$repo = "https://github.com/hormar0/Putte.git"
$branch = "putte-news"

# 1. git on PATH (this window, and permanently for the user if Git is installed but not on PATH)
if (-not (Get-Command git -ErrorAction SilentlyContinue)) {
    $g = "C:\Program Files\Git\cmd"
    if (Test-Path "$g\git.exe") {
        $env:Path += ";$g"
        $u = [Environment]::GetEnvironmentVariable("Path", "User")
        if ($u -notlike "*$g*") { [Environment]::SetEnvironmentVariable("Path", "$u;$g", "User") }
        Write-Host "Added $g to your PATH."
    } else {
        throw "Git for Windows not found in $g. Install it from https://git-scm.com/download/win first."
    }
}

# 2. clone the repo (or update it if it is already there)
if (-not (Test-Path "$src\.git")) {
    git clone -b $branch $repo $src
} else {
    git -C $src fetch origin $branch
    git -C $src checkout $branch
    git -C $src reset --hard origin/$branch
}
Write-Host "Repo ready in $src"

# 3. install or update the app in C:\kastrup
if (Test-Path "$dst\kastrup.py") {
    # already installed: just update the files and restart
    & "$src\update-putte.ps1"
} else {
    # fresh install into C:\kastrup
    New-Item -ItemType Directory -Force -Path $dst | Out-Null
    Copy-Item -Force "$src\app\*" $dst -Recurse
    # the icon files travel as base64 text in git (*.b64) - decode them into real files
    foreach ($b in Get-ChildItem "$dst\static\*.b64" -ErrorAction SilentlyContinue) {
        $name = $b.Name -replace '\.b64$', ''
        [IO.File]::WriteAllBytes("$dst\static\$name", [Convert]::FromBase64String((Get-Content $b.FullName -Raw)))
    }
    if (-not (Test-Path "$dst\kastrup.env")) { Copy-Item "$dst\kastrup.env.example" "$dst\kastrup.env" }
    if (-not (Get-Command py -ErrorAction SilentlyContinue)) {
        winget install -e --id Python.Python.3.13 --source winget --accept-source-agreements --accept-package-agreements
        $env:Path = [Environment]::GetEnvironmentVariable("Path", "Machine") + ";" + [Environment]::GetEnvironmentVariable("Path", "User")
    }
    py -m pip install --upgrade -r "$dst\requirements.txt"
    py -m playwright install chromium
    Start-Process -FilePath "py" -ArgumentList "kastrup.py" -WorkingDirectory $dst -WindowStyle Minimized
    Write-Host "Putte installed in $dst and started. Edit $dst\kastrup.env (room name, calendar link, PIN), then open the console: the TV shows the address."
}

# 4. shortcuts on the desktop and START WITH WINDOWS (idempotent - always ensured, with the Putte icon)
$ws = New-Object -ComObject WScript.Shell
$desk = [Environment]::GetFolderPath("Desktop")
$ico = "$dst\static\putte-icon.ico,0"
foreach ($s in @(@("Putte", "Kastrup.bat"), @("Putte setup", "Kastrup_Setup.bat"), @("Putte update", "Kastrup_Update.bat"))) {
    $l = $ws.CreateShortcut("$desk\$($s[0]).lnk")
    $l.TargetPath = "$dst\$($s[1])"; $l.WorkingDirectory = $dst; $l.IconLocation = $ico; $l.Save()
}
Set-Content -Path "$desk\Putte settings.url" -Value "[InternetShortcut]`r`nURL=https://localhost:8770/settings`r`nIconFile=$dst\static\putte-icon.ico`r`nIconIndex=0`r`n" -Encoding ASCII
$startup = [Environment]::GetFolderPath("Startup")
$l = $ws.CreateShortcut("$startup\Putte.lnk")
$l.TargetPath = "$dst\Kastrup.bat"; $l.WorkingDirectory = $dst; $l.WindowStyle = 7; $l.IconLocation = $ico; $l.Save()
Write-Host "Shortcuts created with the Putte icon. Putte now starts with Windows (Startup folder: Putte.lnk)."

# 5. open the console port in the firewall (asks for admin once)
netsh advfirewall firewall delete rule name=Putte-console >$null 2>&1
netsh advfirewall firewall add rule name=Putte-console dir=in action=allow protocol=TCP localport=8770 | Out-Null

# 6. daily automatic update from GitHub (runs update-putte.ps1 every morning)
$task = "Putte daily update"
$tr = "powershell -NoProfile -ExecutionPolicy Bypass -File C:\putte-src\update-putte.ps1"
schtasks /Create /TN $task /TR $tr /SC DAILY /ST 08:00 /F | Out-Null
Write-Host "Scheduled task '$task' registered: Putte updates itself from GitHub every day at 08:00."
Write-Host "Done."
