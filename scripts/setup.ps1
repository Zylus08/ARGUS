param([switch]$Live, [switch]$Locked, [string]$Python = 'python')
$ErrorActionPreference = 'Stop'
Set-Location (Join-Path $PSScriptRoot '..')
if (-not (Test-Path '.venv\Scripts\python.exe')) {
    try { & $Python -c 'import sys; sys.exit(0 if (3,11) <= sys.version_info[:2] <= (3,13) else 1)' }
    catch { throw 'Python 3.11–3.13 was not found. Pass its executable path using -Python.' }
    if ($LASTEXITCODE -ne 0) { throw 'Python must be version 3.11–3.13. Pass a compatible executable path using -Python.' }
    if ($Locked) {
        & $Python -c 'import sys; sys.exit(0 if sys.platform == "win32" and sys.version_info[:2] == (3, 12) else 1)'
        if ($LASTEXITCODE -ne 0) { throw 'Locked setup requires Windows and Python 3.12. Pass a compatible executable path using -Python.' }
    }
    & $Python -m venv .venv
    if ($LASTEXITCODE -ne 0) { throw 'Could not create virtual environment.' }
}
$python = Join-Path (Get-Location) '.venv\Scripts\python.exe'
if ($Locked) {
    & $python -c 'import sys; sys.exit(0 if sys.platform == "win32" and sys.version_info[:2] == (3, 12) else 1)'
    if ($LASTEXITCODE -ne 0) { throw 'Locked setup requires Windows and Python 3.12. Create a compatible .venv before retrying.' }
    & $python -m pip install --no-deps -r requirements-lock-win-py312.txt
    if ($LASTEXITCODE -ne 0) { throw 'Locked dependency installation failed.' }
    & $python -m pip install --no-deps --no-build-isolation -e .
}
elseif ($Live) { & $python -m pip install -e '.[dev,live]' }
else { & $python -m pip install -e '.[dev]' }
if ($LASTEXITCODE -ne 0) { throw 'Dependency installation failed.' }
if ($Locked) {
    & $python -m pip check
    if ($LASTEXITCODE -ne 0) { throw 'Locked environment contains incompatible or missing dependencies.' }
}
Write-Host 'Setup complete. Run scripts/start.ps1 to start the synthetic demo.'
