#!/bin/sh
set -eu

if [ ! -x ".build-venv/bin/python" ]; then
  python3 -m venv .build-venv
fi
.build-venv/bin/python -m pip install -r requirements-build.txt
rm -rf dist/NetDeploy-Console
rm -rf dist/NetDeploy-Console.app
.build-venv/bin/python -m PyInstaller --clean --onedir \
  --name NetDeploy-Console \
  --collect-submodules serial.tools \
  --collect-submodules paramiko \
  --collect-data paramiko \
  --windowed --osx-bundle-identifier io.netdeploy.console \
  --icon assets/netdeploy.icns \
  --add-data "assets/netdeploy.ico:assets" \
  --add-data "inventory.example.json:." \
  netdeploy_gui.py
echo "Built dist/NetDeploy-Console.app for this macOS architecture."
