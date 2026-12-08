$ErrorActionPreference = "Stop"

if (-not (Test-Path ".build-venv\Scripts\python.exe")) {
  py -m venv .build-venv
}
.\.build-venv\Scripts\python.exe -m pip install -r requirements-build.txt
if (Test-Path "dist\HYA-Switch-Deploy.exe") {
  Remove-Item "dist\HYA-Switch-Deploy.exe" -Force
}
.\.build-venv\Scripts\python.exe -m PyInstaller --clean --onefile `
  --name HYA-Switch-Deploy `
  --collect-submodules serial.tools `
  --collect-submodules paramiko `
  --collect-data paramiko `
  --windowed `
  --add-data "inventory.example.json;." `
  hya_gui.py
Write-Host "Built dist\HYA-Switch-Deploy.exe for this Windows architecture."
