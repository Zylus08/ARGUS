param([switch]$Live, [string]$Python = 'python')
$ErrorActionPreference = 'Stop'
Set-Location (Join-Path $PSScriptRoot '..')
if (-not (Test-Path '.venv\Scripts\python.exe')) {
    try { & $Python -c 'import sys; sys.exit(0 if (3,11) <= sys.version_info[:2] <= (3,13) else 1)' }
    catch { throw 'Python 3.11–3.13 was not found. Pass its executable path using -Python.' }
    if ($LASTEXITCODE -ne 0) { throw 'Python must be version 3.11–3.13. Pass a compatible executable path using -Python.' }
    & $Python -m venv .venv
    if ($LASTEXITCODE -ne 0) { throw 'Could not create virtual environment.' }
}
$python = Join-Path (Get-Location) '.venv\Scripts\python.exe'
if ($Live) { & $python -m pip install -e '.[dev,live]' }
else { & $python -m pip install -e '.[dev]' }
if ($LASTEXITCODE -ne 0) { throw 'Dependency installation failed.' }
Write-Host 'Setup complete. Run scripts/start.ps1 to start the synthetic demo.'
