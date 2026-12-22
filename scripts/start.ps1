[CmdletBinding()]
param([switch]$Web)
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
$TaskRoot = Split-Path -Parent $PSScriptRoot
Set-Location $TaskRoot
$TaskPython = Join-Path $TaskRoot '.venv\Scripts\python.exe'
if (-not (Test-Path $TaskPython)) { throw 'Exécutez scripts/install.ps1 avant le démarrage.' }
if ($Web) {
    & npm run build
    if ($LASTEXITCODE -ne 0) { throw 'Compilation de l’interface impossible.' }
    Write-Host 'Ouvrez l’adresse de session affichée par le service. Ctrl+C arrête le service et les flux audio.'
    & $TaskPython -m voxforge.api --ui (Join-Path $TaskRoot 'dist')
} else {
    & npm run desktop
}
if ($LASTEXITCODE -ne 0) { throw "Le démarrage a échoué (code $LASTEXITCODE)." }
