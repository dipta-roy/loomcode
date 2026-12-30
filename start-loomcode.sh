#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

PYTHON_BIN="${PYTHON:-python3}"
if ! command -v "$PYTHON_BIN" >/dev/null 2>&1; then
  PYTHON_BIN="python"
fi
if ! command -v "$PYTHON_BIN" >/dev/null 2>&1; then
  echo "[ERROR] Python 3 is not installed or not in PATH."
  exit 1
fi

if [ ! -f "$SCRIPT_DIR/.venv/bin/activate" ]; then
  echo "Creating Python virtual environment in $SCRIPT_DIR/.venv..."
  "$PYTHON_BIN" -m venv "$SCRIPT_DIR/.venv"
fi

# shellcheck disable=SC1091
source "$SCRIPT_DIR/.venv/bin/activate"

if ! python -c "import fastapi, uvicorn, watchdog, cryptography" >/dev/null 2>&1; then
  echo "Installing Python dependencies from requirements.txt..."
  pip install -r "$SCRIPT_DIR/requirements.txt"
fi

if [ "$#" -eq 0 ]; then
  exec python "$SCRIPT_DIR/loomcode_cli.py" --ui
else
  exec python "$SCRIPT_DIR/loomcode_cli.py" "$@"
fi
