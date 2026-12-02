# Kastrup update on the Lenovo: installs the newest Kastrup.zip from Downloads, then deletes it.
$ErrorActionPreference = "Stop"
$dl = Join-Path $env:USERPROFILE "Downloads"
$zip = Get-ChildItem -Path $dl -Filter "Kastrup*.zip" -File -ErrorAction SilentlyContinue
$zip = @($zip) + @(Get-ChildItem -Path $dl -Directory -ErrorAction SilentlyContinue | ForEach-Object { Get-ChildItem -Path $_.FullName -Filter "Kastrup*.zip" -File -ErrorAction SilentlyContinue })
$zip = $zip | Where-Object { $_ } | Sort-Object LastWriteTime -Descending | Select-Object -First 1
if (-not $zip) {
  Write-Host "There's no Kastrup.zip in Downloads. Download it from Claude, then run Kastrup update again." -ForegroundColor Yellow
  exit 1
}
Write-Host "Installing from: $($zip.FullName)" -ForegroundColor Yellow
$pkg = Join-Path $env:TEMP "kastrup_pkg"
if (Test-Path $pkg) { Remove-Item $pkg -Recurse -Force }
Unblock-File -Path $zip.FullName -ErrorAction SilentlyContinue
try { Expand-Archive -Path $zip.FullName -DestinationPath $pkg -Force }
catch { Write-Host "That zip couldn't be opened. Download Kastrup.zip again." -ForegroundColor Red; exit 1 }
$installer = Join-Path $pkg "Kastrup\kastrup_install.ps1"
if (-not (Test-Path $installer)) { Write-Host "That zip isn't a Kastrup package. Download Kastrup.zip again." -ForegroundColor Red; exit 1 }
& powershell -NoProfile -ExecutionPolicy Bypass -File $installer
if ($LASTEXITCODE -ne 0) { Write-Host "The update stopped. Kastrup.zip is left in Downloads." -ForegroundColor Red; exit 1 }
# Installed: the zips and the unpacked copy aren't needed any more
Get-ChildItem -Path $dl -Filter "Kastrup*.zip" -File -Recurse -Depth 1 -ErrorAction SilentlyContinue | Remove-Item -Force -ErrorAction SilentlyContinue
Remove-Item $pkg -Recurse -Force -ErrorAction SilentlyContinue
Write-Host "Deleted Kastrup.zip from Downloads." -ForegroundColor Green
