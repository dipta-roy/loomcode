#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

echo "============================================"
echo "  LoomCode - Clean Workspace"
echo "============================================"
echo

rm -rf "$SCRIPT_DIR/build" "$SCRIPT_DIR/.certs" "$SCRIPT_DIR/tmp"
rm -f "$SCRIPT_DIR/loomcode.exe" "$SCRIPT_DIR/loomcode"
find "$SCRIPT_DIR" -maxdepth 3 -type d -name "__pycache__" -exec rm -rf {} + 2>/dev/null || true
rm -f "$SCRIPT_DIR"/*.log "$SCRIPT_DIR"/*.tmp

CLEAN_ALL="n"
if [[ "${1:-}" == "--all" || "${1:-}" == "-a" ]]; then
  CLEAN_ALL="y"
else
  read -r -p "Also remove .venv? (y/N): " CLEAN_ALL || true
fi

if [[ "${CLEAN_ALL,,}" == "y" ]]; then
  rm -rf "$SCRIPT_DIR/.venv"
fi

echo
echo "Clean complete."
