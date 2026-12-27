# app/build.ps1 — build Jarvis.exe, the laptop app (pywebview + PyInstaller).
$ErrorActionPreference = "Continue"
Set-Location $PSScriptRoot
python -m PyInstaller --noconfirm --onefile --noconsole --name Jarvis --icon "$((Resolve-Path ..\jarvis.ico).Path)" `
  --distpath ..\data\build_tmp\out --workpath ..\data\build_tmp --specpath ..\data\build_tmp jarvis_app.py
if ($LASTEXITCODE -ne 0) { throw "build failed ($LASTEXITCODE)" }
# Windows will not overwrite a running program but it does let it be renamed, so a Jarvis that
# is open carries on as it is and the new one is used from the next start.
$exe = Join-Path (Split-Path $PSScriptRoot) "Jarvis.exe"
if (Test-Path $exe) { Move-Item $exe "..\data\build_tmp\Jarvis-old-$(Get-Date -Format yyyyMMddHHmmss).exe" }
Move-Item "..\data\build_tmp\out\Jarvis.exe" $exe
Write-Host "Jarvis.exe built in $(Split-Path $PSScriptRoot)"
