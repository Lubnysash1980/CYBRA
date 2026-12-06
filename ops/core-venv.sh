#!/usr/bin/env bash
# Prepare an isolated core Python runtime; never launch live executors.
set -euo pipefail
umask 077
ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)"
cd "$ROOT"
mode="${1:---check}"
[[ $# -le 1 ]] || exit 2
case "$mode" in --prepare|--check) ;; *) echo "Usage: bash ops/core-venv.sh [--prepare|--check]" >&2; exit 2 ;; esac
VENV="$ROOT/.venv-core"
[[ ! -L "$VENV" ]] || { echo "Refusing symlink venv" >&2; exit 2; }
if [[ ! -e "$VENV" ]]; then
  python3 -m venv --without-pip "$VENV"
fi
PY="$VENV/bin/python"
[[ -x "$PY" && -f "$VENV/pyvenv.cfg" ]] || { echo "Invalid core venv" >&2; exit 2; }
"$PY" -I -c 'import sys; assert sys.prefix != sys.base_prefix and sys.prefix == sys.argv[1]' "$VENV"
if [[ "$mode" == --prepare ]]; then
  printf 'CORE_VENV=%s\n' "$PY"
  exit 0
fi
exec "$PY" -I "$ROOT/ops/core-venv-check.py" "$ROOT"
