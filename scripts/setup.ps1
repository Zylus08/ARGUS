param([switch]$Live)
$ErrorActionPreference = 'Stop'
Set-Location (Join-Path $PSScriptRoot '..')
if (-not (Test-Path '.venv\Scripts\python.exe')) {
    py -3 -m venv .venv
    if ($LASTEXITCODE -ne 0) { throw 'Could not create virtual environment.' }
}
$python = Join-Path (Get-Location) '.venv\Scripts\python.exe'
if ($Live) { & $python -m pip install -e '.[dev,live]' }
else { & $python -m pip install -e '.[dev]' }
if ($LASTEXITCODE -ne 0) { throw 'Dependency installation failed.' }
Write-Host 'Setup complete. Run scripts/start.ps1 to start the synthetic demo.'
