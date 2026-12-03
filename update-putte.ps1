# update-putte.ps1 - pull the newest putte-news branch from GitHub and install it over C:\kastrup.
# Safe to run any time: kastrup.env, sign-in tokens and logs in C:\kastrup are kept.
$ErrorActionPreference = "Stop"
$git = "git"
if (-not (Get-Command git -ErrorAction SilentlyContinue)) {
    $g = "C:\Program Files\Git\cmd\git.exe"
    if (Test-Path $g) { $git = $g } else { throw "Git not found. Install Git for Windows (https://git-scm.com/download/win) or add git to PATH." }
}
$src = "C:\putte-src"
$dst = "C:\kastrup"

if (-not (Test-Path "$src\.git")) {
    & $git clone -b putte-news https://github.com/hormar0/Putte.git $src
} else {
    & $git -C $src fetch origin putte-news
    & $git -C $src checkout putte-news
    & $git -C $src reset --hard origin/putte-news
}

# install the app files over the running install (env, tokens, data stay)
New-Item -ItemType Directory -Force -Path $dst | Out-Null
Copy-Item -Force "$src\app\*" $dst -Recurse

# the icon files travel as base64 text in git (*.b64) - decode them into real files
foreach ($b in Get-ChildItem "$dst\static\*.b64" -ErrorAction SilentlyContinue) {
    $name = $b.Name -replace '\.b64$', ''
    [IO.File]::WriteAllBytes("$dst\static\$name", [Convert]::FromBase64String((Get-Content $b.FullName -Raw)))
    Write-Host "Decoded $name"
}
Write-Host "Installed the newest Putte from GitHub into $dst"

# restart Putte through its own API, if it is running (try new and old PIN header names)
$pin = ""
if (Test-Path "$dst\kastrup.env") {
    $m = Select-String -Path "$dst\kastrup.env" -Pattern '^\s*KASTRUP_PIN\s*=\s*"?(\d+)"?' -ErrorAction SilentlyContinue
    if ($m) { $pin = $m.Matches[0].Groups[1].Value }
}
$restarted = $false
foreach ($hdr in @("X-Putte-Pin", "X-Kastrup-Pin")) {
    try {
        $h = @{ "Content-Type" = "application/json" }
        if ($pin) { $h[$hdr] = $pin }
        Invoke-WebRequest -Uri "https://127.0.0.1:8770/api/restart" -Method POST -Headers $h -Body "{}" -SkipCertificateCheck -TimeoutSec 10 | Out-Null
        $restarted = $true
        break
    } catch { }
}
if ($restarted) {
    Write-Host "Putte updated and restarted."
} else {
    Write-Host "Putte updated. It wasn't running (or refused the restart) - start it with the Putte shortcut on the desktop."
}
