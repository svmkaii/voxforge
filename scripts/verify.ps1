[CmdletBinding()]
param()
$ErrorActionPreference = 'Stop'
$TaskRoot = Split-Path -Parent $PSScriptRoot
Set-Location $TaskRoot
$TaskPython = Join-Path $TaskRoot '.venv\Scripts\python.exe'
if (-not (Test-Path $TaskPython)) { throw 'Environnement Python absent.' }
& $TaskPython -m voxforge.diagnostics
if ($LASTEXITCODE -ne 0) { throw 'Diagnostic impossible.' }
& $TaskPython -m pytest -q
if ($LASTEXITCODE -ne 0) { throw 'Des tests logiciels ont échoué.' }
& npm test
if ($LASTEXITCODE -ne 0) { throw 'Des tests interface ont échoué.' }
& npm run build
if ($LASTEXITCODE -ne 0) { throw 'Compilation interface en échec.' }
& cargo check --locked --manifest-path apps/desktop/src-tauri/Cargo.toml
if ($LASTEXITCODE -ne 0) { throw 'Vérification Rust en échec.' }
Write-Host 'Vérifications logicielles terminées. Microphone, DirectML RVC et Discord nécessitent les tests manuels documentés.'
