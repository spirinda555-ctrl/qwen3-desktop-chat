#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT"

if [[ ! -x "$ROOT/.venv/bin/python" ]]; then
  echo "Python environment not found. Run ./setup.sh first." >&2
  exit 1
fi

source "$ROOT/.venv/bin/activate"
exec python "$ROOT/qwen_app.py" "$@"
