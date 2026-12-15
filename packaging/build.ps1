param(
    [string]$Version = "0.1.0"
)

$ErrorActionPreference = "Stop"
$Root = (Resolve-Path "$PSScriptRoot\..").Path
Set-Location $Root

Write-Host "==> [1/4] Building Web Cockpit (apps/dashboard)..." -ForegroundColor Cyan
Set-Location "$Root\apps\dashboard"
if (-not (Test-Path "$Root\apps\dashboard\node_modules")) {
    if (Test-Path "$Root\apps\dashboard\package-lock.json") {
        npm ci --silent
    } else {
        npm install
    }
    if ($LASTEXITCODE -ne 0) { throw "Dashboard npm install failed" }
}
npm run build
if ($LASTEXITCODE -ne 0) { throw "Dashboard build failed" }

Set-Location $Root
Write-Host "==> [2/4] Building standalone Windows bundle via PyInstaller..." -ForegroundColor Cyan
.\.venv\Scripts\pyinstaller.exe --noconfirm --clean "$Root\packaging\deskpilot.spec"
if ($LASTEXITCODE -ne 0) { throw "PyInstaller build failed" }

New-Item -ItemType Directory -Force -Path "$Root\release-artifacts" | Out-Null
$ZipPath = "$Root\release-artifacts\DeskPilot-$Version-win64-portable.zip"
if (Test-Path $ZipPath) { Remove-Item $ZipPath -Force }

Write-Host "==> [3/4] Creating portable ZIP archive ($ZipPath)..." -ForegroundColor Cyan
Compress-Archive -Path "$Root\dist\DeskPilot\*" -DestinationPath $ZipPath -CompressionLevel Optimal

$Iscc = Get-Command "ISCC.exe" -ErrorAction SilentlyContinue
if (-not $Iscc) {
    $DefaultIscc = "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe"
    if (Test-Path $DefaultIscc) { $Iscc = Get-Item $DefaultIscc }
}

if ($Iscc) {
    Write-Host "==> [4/4] Building Inno Setup installer..." -ForegroundColor Cyan
    & $Iscc "/DMyAppVersion=$Version" "$Root\packaging\windows\deskpilot.iss"
    if ($LASTEXITCODE -ne 0) { throw "Inno Setup compilation failed" }
} else {
    Write-Host "==> [4/4] Skipping Inno Setup (ISCC.exe not installed). Portable ZIP ready at $ZipPath" -ForegroundColor Yellow
}

Write-Host "Done! Standalone directory: $Root\dist\DeskPilot" -ForegroundColor Green
