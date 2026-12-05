#!/usr/bin/env bash
# CYBRA Oracle MEGA INIT: read-only dashboard, no wallets or executors.
set -Eeuo pipefail
umask 077
trap 'echo "CYBRA INIT failed at line $LINENO" >&2' ERR
repo=https://github.com/Lubnysash1980/CYBRA.git
sha=e4351a19678e0ce9e6a4e9ca3f426b0084c834aa
root="$HOME/cybra-oracle-dashboard"
init="$HOME/.local/share/cybra-oracle-init"
units="$HOME/.config/systemd/user"
[[ $(id -u) != 0 ]] || { echo 'Use the regular VM user ubuntu/opc, not root.' >&2; exit 2; }
[[ "$HOME" =~ ^/[A-Za-z0-9_./-]+$ ]] || exit 2
command -v systemctl >/dev/null
command -v loginctl >/dev/null
if ! command -v git >/dev/null || ! command -v python3 >/dev/null; then
  if command -v apt-get >/dev/null; then
    sudo -n apt-get update
    sudo -n apt-get install -y git python3 ca-certificates
  elif command -v dnf >/dev/null; then
    sudo -n dnf install -y git python3 ca-certificates
  else
    echo 'Unsupported package manager' >&2; exit 2
  fi
fi
if [[ $(loginctl show-user "$(id -un)" -p Linger --value 2>/dev/null || true) != yes ]]; then
  sudo -n loginctl enable-linger "$(id -un)"
fi
export XDG_RUNTIME_DIR="/run/user/$(id -u)"
export DBUS_SESSION_BUS_ADDRESS="unix:path=$XDG_RUNTIME_DIR/bus"
for i in {1..20}; do
  systemctl --user show-environment >/dev/null 2>&1 && break
  sleep 1
done
systemctl --user show-environment >/dev/null
for d in "$root" "$init" "$units"; do
  [[ ! -L "$d" ]] || { echo "Unexpected symlink: $d" >&2; exit 1; }
done
mkdir -p "$units" "$init"/{init,config,state,logs,backups,cache,run}
for d in "$init"/{init,config,state,logs,backups,cache,run}; do
  [[ ! -L "$d" ]] || exit 1
done
# Refuse to replace services not created by a known CYBRA dashboard patch.
managed() { [[ ! -L "$1" ]] && grep -Eq '^# CYBRA (oracle full autopatch|dashboard managed unit|oracle mega init)$' "$1"; }
service="$units/cybra-dashboard.service"
health="$units/cybra-dashboard-health.service"
timer="$units/cybra-dashboard-health.timer"
for f in "$service" "$health" "$timer"; do
  if [[ -e "$f" || -L "$f" ]]; then
    managed "$f" || { echo "Unmanaged file: $f" >&2; exit 1; }
  fi
done
# The earlier paste-in patch used an alternate health timer.
oldtimer="$units/cybra-check.timer"
oldservice="$units/cybra-check.service"
old=0
if [[ -e "$oldtimer" || -L "$oldtimer" || -e "$oldservice" || -L "$oldservice" ]]; then
  for f in "$oldtimer" "$oldservice"; do
    [[ -f "$f" && ! -L "$f" ]] && grep -qx '# CYBRA managed health' "$f" || { echo "Unmanaged previous health unit: $f" >&2; exit 1; }
  done
  old=1
fi
for f in "$init/config/dashboard.env" "$init/init/health.sh" "$init/init/manifest.txt" "$init/state/health.txt"; do
  [[ ! -L "$f" ]] || exit 1
done
if [[ ! -e "$root" ]]; then
  git clone --single-branch --branch main "$repo" "$root"
fi
[[ -d "$root/.git" && $(git -C "$root" remote get-url origin) == "$repo" ]] || { echo 'Unexpected checkout' >&2; exit 1; }
[[ -z $(git -C "$root" status --porcelain --untracked-files=no) ]] || { echo 'Tracked changes: refusing overwrite' >&2; exit 1; }
git -C "$root" fetch origin main
git -C "$root" merge-base --is-ancestor "$sha" FETCH_HEAD
git -C "$root" checkout --detach "$sha"
cd "$root"
python3 tests/test_runtime_dashboard.py
py=$(command -v python3)
[[ "$py" =~ ^/[A-Za-z0-9_./-]+$ ]] || exit 2
backup=$(mktemp -d "$init/backups/units.XXXXXXXX")
for f in "$service" "$health" "$timer"; do
  [[ ! -f "$f" ]] || cp -p -- "$f" "$backup/"
done
cat > "$init/config/dashboard.env" <<EOF
CYBRA_ROOT=$root
CYBRA_WEB_PORT=8765
EOF
printf 'commit=%s\nmode=read-only-dashboard\nhealth_interval_seconds=600\n' "$sha" > "$init/init/manifest.txt"
cat > "$service" <<EOF
# CYBRA oracle mega init
[Unit]
Description=CYBRA read-only dashboard
StartLimitIntervalSec=60
StartLimitBurst=5
[Service]
WorkingDirectory=$root
EnvironmentFile=$init/config/dashboard.env
ExecStart=$py $root/bin/cybra_web_server.py
Restart=on-failure
RestartSec=5
NoNewPrivileges=true
UMask=0077
[Install]
WantedBy=default.target
EOF
cat > "$init/init/health.sh" <<'HEALTH'
#!/usr/bin/env bash
set -euo pipefail
state="$HOME/.local/share/cybra-oracle-init/state/health.txt"
probe() { python3 -c 'import urllib.request; assert urllib.request.urlopen("http://127.0.0.1:8765/healthz",timeout=3).read().strip()==b"OK"'; }
record() { printf '%s %s\n' "$(date -u +%FT%TZ)" "$1" > "$state"; }
if systemctl --user is-active --quiet cybra-dashboard.service && probe 2>/dev/null; then record OK; exit 0; fi
record RESTARTING
if ! systemctl --user restart cybra-dashboard.service; then record FAILED; exit 1; fi
for i in {1..15}; do
  if systemctl --user is-active --quiet cybra-dashboard.service && probe 2>/dev/null; then record RECOVERED; exit 0; fi
  sleep 1
done
record FAILED
exit 1
HEALTH
chmod 700 "$init/init/health.sh"
cat > "$health" <<EOF
# CYBRA oracle mega init
[Unit]
Description=CYBRA health check
[Service]
Type=oneshot
ExecStart=/bin/bash $init/init/health.sh
TimeoutStartSec=90
EOF
cat > "$timer" <<'EOF'
# CYBRA oracle mega init
[Unit]
Description=CYBRA health check every 600 seconds
[Timer]
OnBootSec=60s
OnUnitActiveSec=600s
AccuracySec=1s
[Install]
WantedBy=timers.target
EOF
systemctl --user daemon-reload
systemctl --user enable cybra-dashboard.service
systemctl --user restart cybra-dashboard.service
bash "$init/init/health.sh"
systemctl --user enable --now cybra-dashboard-health.timer
if (( old )); then systemctl --user disable --now cybra-check.timer; fi
systemctl --user is-active cybra-dashboard.service cybra-dashboard-health.timer
printf 'CYBRA MEGA INIT OK\nSHA=%s\nLOCAL HEALTH=OK\nINTERVAL=600s\nINIT=%s\nBACKUP=%s\n' "$sha" "$init" "$backup"
