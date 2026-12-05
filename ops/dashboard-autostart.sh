#!/usr/bin/env bash
# Read-only CYBRA dashboard only. No executors or contract operations.
set -euo pipefail
ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)"
cd "$ROOT"
# Restrict paths used in systemd units and boot scripts.
[[ "$ROOT" =~ ^/[A-Za-z0-9_./-]+$ ]] || { echo "Unsupported checkout path" >&2; exit 2; }
export CYBRA_WEB_PORT=8765
python3 tests/test_runtime_dashboard.py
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
  PY="$(command -v python3)"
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
  if python3 -c 'import urllib.request; assert urllib.request.urlopen("http://127.0.0.1:8765/healthz", timeout=2).read().strip() == b"OK"' 2>/dev/null; then
    echo "CYBRA dashboard health endpoint OK"; exit 0
  fi
  sleep 1
done
echo "Health check failed" >&2
exit 1
