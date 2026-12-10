$ErrorActionPreference = "Stop"

if (-not (Test-Path ".build-venv\Scripts\python.exe")) {
  py -m venv .build-venv
}
.\.build-venv\Scripts\python.exe -m pip install -r requirements-build.txt
if (Test-Path "dist\NetDeploy-Console.exe") {
  Remove-Item "dist\NetDeploy-Console.exe" -Force
}
.\.build-venv\Scripts\python.exe -m PyInstaller --clean --onefile `
  --name NetDeploy-Console `
  --collect-submodules serial.tools `
  --collect-submodules paramiko `
  --collect-data paramiko `
  --windowed `
  --icon assets/netdeploy.ico `
  --add-data "assets/netdeploy.ico;assets" `
  --add-data "inventory.example.json;." `
  netdeploy_gui.py
Write-Host "Built dist\NetDeploy-Console.exe for this Windows architecture."
