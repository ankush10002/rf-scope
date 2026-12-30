#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")"
python3 -m pip install --upgrade pip pyinstaller
python3 -m PyInstaller --clean --noconfirm rf_scope.spec
echo "Built Linux binary at: dist/RF-Scope"
