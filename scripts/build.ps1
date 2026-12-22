[CmdletBinding()]
param([switch]$Installer)
$ErrorActionPreference = 'Stop'
$TaskRoot = Split-Path -Parent $PSScriptRoot
Set-Location $TaskRoot
$TaskPython = Join-Path $TaskRoot '.venv\Scripts\python.exe'
if (-not (Test-Path $TaskPython)) { throw 'Exécutez scripts/install.ps1.' }
& $TaskPython -m pytest -q
if ($LASTEXITCODE -ne 0) { throw 'Tests Python en échec.' }
& npm test
if ($LASTEXITCODE -ne 0) { throw 'Tests TypeScript en échec.' }
& $TaskPython -m PyInstaller --noconfirm --clean --onefile --name voxforge-service --paths services --collect-all onnxruntime --collect-all _sounddevice_data --distpath apps/desktop/src-tauri/resources --workpath .local/pyinstaller --specpath .local services/run_service.py
if ($LASTEXITCODE -ne 0) { throw 'Packaging Python en échec.' }
# The complete service is embedded into the desktop EXE by Rust. RVC libraries
# and pretrained weights stay beside the application rather than being extracted
# from several gigabytes of executable data at every launch.
$TaskRust = Join-Path $env:USERPROFILE '.rustup/toolchains/stable-x86_64-pc-windows-msvc/bin'
if (-not (Get-Command cargo -ErrorAction SilentlyContinue) -and (Test-Path "$TaskRust/cargo.exe")) {
    $env:Path = "$TaskRust;$env:Path"
}
# Some Build Tools installations have no vswhere registration. Configure the
# compiler and Windows SDK paths explicitly when found in the standard layout.
$TaskVisualStudio = Join-Path ${env:ProgramFiles(x86)} 'Microsoft Visual Studio'
$TaskCompiler = Get-ChildItem "$TaskVisualStudio/*/BuildTools/VC/Tools/MSVC/*" -Directory -ErrorAction SilentlyContinue | Sort-Object Name -Descending | Select-Object -First 1
$TaskSdk = Get-ChildItem "${env:ProgramFiles(x86)}/Windows Kits/10/Lib/*" -Directory -ErrorAction SilentlyContinue | Sort-Object Name -Descending | Select-Object -First 1
if ($TaskCompiler -and $TaskSdk) {
    $env:Path = "$($TaskCompiler.FullName)/bin/Hostx64/x64;$env:Path"
    $env:LIB = "$($TaskCompiler.FullName)/lib/x64;$($TaskSdk.FullName)/um/x64;$($TaskSdk.FullName)/ucrt/x64;$env:LIB"
}
if ($Installer) { & npm run desktop:build } else { & npm run desktop:build -- --no-bundle }
if ($LASTEXITCODE -ne 0) { throw 'Build Windows / NSIS en échec.' }
Copy-Item -LiteralPath 'apps/desktop/src-tauri/target/release/voxforge-desktop.exe' -Destination 'VOXFORGE AI.exe' -Force
Write-Host 'Prêt : double-cliquez sur VOXFORGE AI.exe. Le moteur présent dans engine/ ou .local/wokada-v1/MMVCServerSIO démarre automatiquement.'
