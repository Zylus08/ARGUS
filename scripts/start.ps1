param([string]$Database = 'data/client_demo.sqlite', [int]$Instruments = 20, [int]$Port = 8000)
$ErrorActionPreference = 'Stop'
Set-Location (Join-Path $PSScriptRoot '..')
$python = Join-Path (Get-Location) '.venv\Scripts\python.exe'
if (-not (Test-Path $python)) { throw 'Run scripts/setup.ps1 first.' }
if (-not (Test-Path $Database)) {
    & $python scripts/seed_demo.py --db $Database --instruments $Instruments --demonstration-strategy
    if ($LASTEXITCODE -ne 0) { throw 'Synthetic data creation failed.' }
}
$env:ARGUS_DB_PATH = $Database
Write-Host "Local app: http://127.0.0.1:$Port/app/ (stop with Ctrl+C)."
Write-Host 'Use Enable synthetic replay to see provisional historical fixture results.'
& $python -m uvicorn argus.api:app --host 127.0.0.1 --port $Port
