[CmdletBinding()]
param([switch]$SkipChecks)
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
$TaskRoot = Split-Path -Parent $PSScriptRoot
Set-Location $TaskRoot

function Invoke-Checked {
    param([string]$Executable, [string[]]$Arguments)
    & $Executable @Arguments
    if ($LASTEXITCODE -ne 0) { throw "Échec de $Executable (code $LASTEXITCODE)." }
}

Write-Host 'VOXFORGE AI — installation des dépendances de développement depuis PyPI / npm.'
Write-Host 'Aucun modèle vocal, moteur w-okada, pilote ou logiciel système ne sera téléchargé.'
foreach ($TaskCommand in @('py', 'node', 'npm', 'cargo')) {
    if (-not (Get-Command $TaskCommand -ErrorAction SilentlyContinue)) {
        throw "Prérequis absent : $TaskCommand. Consultez docs/installation-windows.md."
    }
}
Invoke-Checked py @('-3.12', '-c', 'import sys; assert sys.maxsize > 2**32, "Python x64 requis"')
Invoke-Checked py @('-3.12', '-m', 'venv', '.venv')
$TaskPython = Join-Path $TaskRoot '.venv\Scripts\python.exe'
Invoke-Checked $TaskPython @('-m', 'pip', 'install', 'uv==0.12.19')
$TaskUv = Join-Path $TaskRoot '.venv\Scripts\uv.exe'
Invoke-Checked $TaskUv @('sync', '--frozen', '--extra', 'dev', '--inexact')
Invoke-Checked npm @('ci', '--no-audit')
if (-not $SkipChecks) {
    Invoke-Checked $TaskPython @('-m', 'pytest', '-q')
    Invoke-Checked npm @('test')
    Invoke-Checked npm @('run', 'build')
}
Write-Host 'Dépendances prêtes. Lancez scripts/start.ps1. Le moteur et un modèle autorisé restent nécessaires pour la conversion IA.'
