#!/usr/bin/env bash
# Read-only CYBRA dashboard only. No executors or contract operations.
set -euo pipefail
ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)"
cd "$ROOT"
# Restrict paths used in systemd units and boot scripts.
[[ "$ROOT" =~ ^/[A-Za-z0-9_./-]+$ ]] || { echo "Unsupported checkout path" >&2; exit 2; }
mode="${1:---autostart}"
case "$mode" in
  --autostart|--check|--foreground) ;;
  *) echo "Usage: bash ops/dashboard-autostart.sh [--check|--foreground|--autostart]" >&2; exit 2 ;;
esac
[[ $# -le 1 ]] || exit 2
VENV="$ROOT/.venv-dashboard"
[[ ! -L "$VENV" ]] || { echo "Refusing symlink venv" >&2; exit 2; }
if [[ ! -e "$VENV" ]]; then
  python3 -m venv --without-pip "$VENV"
fi
PY="$VENV/bin/python"
[[ -x "$PY" && -f "$VENV/pyvenv.cfg" ]] || { echo "Invalid dashboard venv" >&2; exit 2; }
"$PY" -c 'import sys; assert sys.prefix != sys.base_prefix and sys.prefix == sys.argv[1]' "$VENV"
export CYBRA_PYTHON="$PY" CYBRA_ROOT="$ROOT" CYBRA_WEB_PORT=8765
"$PY" tests/test_runtime_dashboard.py
if [[ "$mode" == --check ]]; then
  echo "CYBRA dashboard venv check OK"
  exit 0
fi
if [[ "$mode" == --foreground ]]; then
  exec "$PY" "$ROOT/bin/cybra_web_server.py"
fi
if [[ "${PREFIX:-}" == */com.termux/files/usr ]]; then
  command -v pm2 >/dev/null
  export PM2_HOME="$HOME/.cybra-dashboard-pm2"
  pm2 startOrRestart ecosystem.dashboard.config.js --update-env
  pm2 save
  mkdir -p "$HOME/.termux/boot"
  boot="$HOME/.termux/boot/cybra-dashboard"
  if [[ -e "$boot" ]] && ! grep -qx '# CYBRA dashboard managed boot' "$boot"; then
    echo "Existing boot file not managed; refusing overwrite" >&2; exit 1
  fi
  printf '#!%s/bin/bash\n# CYBRA dashboard managed boot\nexport PATH="%s/bin:$PATH"\nexport PM2_HOME="$HOME/.cybra-dashboard-pm2"\nexec pm2 resurrect\n' "$PREFIX" "$PREFIX" > "$boot"
  chmod 700 "$boot"
else
  [[ "$(id -u)" != 0 ]] || { echo "Run as an ordinary user, not root" >&2; exit 2; }
  command -v systemctl >/dev/null
  [[ "$PY" =~ ^/[A-Za-z0-9_./-]+$ ]] || exit 2
  mkdir -p "$HOME/.config/systemd/user"
  unit="$HOME/.config/systemd/user/cybra-dashboard.service"
  if [[ -e "$unit" ]] && ! grep -qx '# CYBRA dashboard managed unit' "$unit"; then
    echo "Existing unit not managed; refusing overwrite" >&2; exit 1
  fi
  cat > "$unit" <<EOF
# CYBRA dashboard managed unit
[Unit]
Description=CYBRA read-only dashboard
After=network.target
[Service]
WorkingDirectory=$ROOT
Environment=CYBRA_ROOT=$ROOT
Environment=CYBRA_WEB_PORT=8765
ExecStart=$PY $ROOT/bin/cybra_web_server.py
Restart=on-failure
RestartSec=5
NoNewPrivileges=true
[Install]
WantedBy=default.target
EOF
  systemctl --user daemon-reload
  systemctl --user enable cybra-dashboard.service
  systemctl --user restart cybra-dashboard.service
  systemctl --user is-active cybra-dashboard.service
  if command -v loginctl >/dev/null && [[ "$(loginctl show-user "$(id -un)" -p Linger --value 2>/dev/null || true)" != yes ]]; then
    echo "Boot without login requires administrator-approved loginctl enable-linger."
  fi
fi
for i in {1..20}; do
  if "$PY" -c 'import urllib.request; assert urllib.request.urlopen("http://127.0.0.1:8765/healthz", timeout=2).read().strip() == b"OK"' 2>/dev/null; then
    echo "CYBRA dashboard health endpoint OK"; exit 0
  fi
  sleep 1
done
echo "Health check failed" >&2
exit 1
