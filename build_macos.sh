#!/bin/sh
set -eu

if [ ! -x ".build-venv/bin/python" ]; then
  python3 -m venv .build-venv
fi
.build-venv/bin/python -m pip install -r requirements-build.txt
rm -rf dist/Network-Deploy
rm -rf dist/Network-Deploy.app
.build-venv/bin/python -m PyInstaller --clean --onedir \
  --name Network-Deploy \
  --collect-submodules serial.tools \
  --collect-submodules paramiko \
  --collect-data paramiko \
  --windowed --osx-bundle-identifier com.hya.switchdeploy \
  --add-data "inventory.example.json:." \
  hya_gui.py
echo "Built dist/Network-Deploy.app for this macOS architecture."
