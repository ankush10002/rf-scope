#!/usr/bin/env bash
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

if command -v python3 >/dev/null 2>&1; then
  exec python3 "$SCRIPT_DIR/rf_scope.py" "$@"
elif command -v python >/dev/null 2>&1; then
  exec python "$SCRIPT_DIR/rf_scope.py" "$@"
else
  echo "Python 3 is required to run RF Scope desktop mode."
  echo "Alternatively, open web/index.html directly in your browser."
  exit 1
fi
