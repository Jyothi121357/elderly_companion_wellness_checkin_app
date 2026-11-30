# One-time setup for the backend (Windows PowerShell).
# Run from the backend folder:   .\setup.ps1
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

# 1. Find Python 3.12 (avoid the 3.14 release candidate)
$python = $null
$candidate = Join-Path $env:LOCALAPPDATA "Programs\Python\Python312\python.exe"
if (Test-Path $candidate) {
    $python = $candidate
} elseif (Get-Command py -ErrorAction SilentlyContinue) {
    try { $python = (& py -3.12 -c "import sys; print(sys.executable)") } catch { $python = $null }
}
$ErrorActionPreference = "Continue"  # let pip print warnings without stopping the script
if (-not $python) {
    Write-Host "Python 3.12 not found. Install it with:  winget install Python.Python.3.12" -ForegroundColor Red
    exit 1
}
Write-Host "Using Python: $python" -ForegroundColor Cyan

# 2. Create the virtual environment
if (-not (Test-Path "venv\Scripts\python.exe")) {
    Write-Host "Creating virtual environment..." -ForegroundColor Cyan
    & $python -m venv venv
}
$venvPython = Join-Path $PSScriptRoot "venv\Scripts\python.exe"
& $venvPython --version

# 3. Install packages
Write-Host "Installing packages (takes a minute)..." -ForegroundColor Cyan
& $venvPython -m pip install --upgrade pip --quiet
& $venvPython -m pip install -r requirements.txt --quiet
if ($LASTEXITCODE -ne 0) {
    Write-Host "Package install failed - send the output to Claude." -ForegroundColor Red
    exit 1
}

# 4. Create .env from the example
if (-not (Test-Path ".env")) {
    Copy-Item ".env.example" ".env"
    Write-Host "Created .env from .env.example" -ForegroundColor Cyan
}

# 5. Run the tests
Write-Host "Running tests..." -ForegroundColor Cyan
& $venvPython -m pytest -q
if ($LASTEXITCODE -eq 0) {
    Write-Host ""
    Write-Host "Setup complete! Start the server with:  .\run.ps1" -ForegroundColor Green
} else {
    Write-Host "Some tests failed - send the output to Claude." -ForegroundColor Red
}
