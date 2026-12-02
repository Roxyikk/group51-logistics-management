$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
try {
    if (-not (Test-Path '.venv-windows\Scripts\python.exe')) {
        py -3 -m venv .venv-windows
        if ($LASTEXITCODE -ne 0) { throw 'Install Python 3.10 or later and try again.' }
    }
    & '.venv-windows\Scripts\python.exe' -m pip install -r requirements.txt
    if ($LASTEXITCODE -ne 0) { throw 'Dependency installation failed. Check your internet connection.' }
    Write-Host 'Open http://127.0.0.1:5001 in your browser. Keep this window open.'
    & '.venv-windows\Scripts\python.exe' run.py
    if ($LASTEXITCODE -ne 0) { throw 'The server stopped unexpectedly. Review the error above.' }
} catch {
    Write-Host $_.Exception.Message -ForegroundColor Red
    Read-Host 'Press Enter to close'
}
