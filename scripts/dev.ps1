$ErrorActionPreference = "Stop"

if (-not (Test-Path ".venv")) {
    Write-Host "Creating Python virtual environment..."
    py -3.10 -m venv .venv
}

Write-Host "Installing DeskPilot workspace packages..."
.\.venv\Scripts\python.exe -m pip install -e packages\deskpilot-core -e packages\deskpilot-platform -e packages\deskpilot-perception -e packages\deskpilot-mcp -e packages\deskpilot-daemon pytest pytest-asyncio

if (-not (Test-Path "apps\dashboard\dist\index.html")) {
    Write-Host "Building React dashboard..."
    Push-Location apps\dashboard
    npm install
    npm run build
    Pop-Location
}

Write-Host "Running environment check..."
.\.venv\Scripts\deskpilot.exe doctor

Write-Host "Starting DeskPilot on http://127.0.0.1:8765 ..."
.\.venv\Scripts\deskpilot.exe start
