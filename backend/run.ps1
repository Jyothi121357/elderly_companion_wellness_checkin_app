# Start the API server (Windows PowerShell).   .\run.ps1
Set-Location $PSScriptRoot
if (-not (Test-Path "venv\Scripts\python.exe")) {
    Write-Host "Run .\setup.ps1 first." -ForegroundColor Red
    exit 1
}
Write-Host "API docs: http://127.0.0.1:8000/docs   (Ctrl+C to stop)" -ForegroundColor Green
& ".\venv\Scripts\python.exe" -m uvicorn app.main:app --reload --port 8000
