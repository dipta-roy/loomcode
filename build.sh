#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

PYTHON_BIN="${PYTHON:-python3}"
command -v "$PYTHON_BIN" >/dev/null 2>&1 || PYTHON_BIN="python"

if [ ! -f "$SCRIPT_DIR/.venv/bin/activate" ]; then
  "$PYTHON_BIN" -m venv "$SCRIPT_DIR/.venv"
fi

# shellcheck disable=SC1091
source "$SCRIPT_DIR/.venv/bin/activate"
python -c "import fastapi, uvicorn, watchdog, cryptography" >/dev/null 2>&1 || pip install -r "$SCRIPT_DIR/requirements.txt"
python "$SCRIPT_DIR/build_dist.py"
