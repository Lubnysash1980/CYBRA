#!/usr/bin/env bash
set -Eeuo pipefail
umask 077
BASE="$HOME/.cybra-oracle"
ROOT="$HOME/CYBRA"
UNITS="$HOME/.config/systemd/user"
mkdir -p "$BASE"/{init,state,logs} "$UNITS"
test -d "$ROOT/.git"
cat > "$BASE/init/git-sync.sh" <<'SYNC'
#!/usr/bin/env bash
set -Eeuo pipefail
umask 077
BASE="$HOME/.cybra-oracle"
ROOT="$HOME/CYBRA"
export GIT_TERMINAL_PROMPT=0
exec 9>"$BASE/state/git-sync.lock"
flock -n 9 || exit 0
WORK=$(mktemp -d "$BASE/state/sync.XXXXXXXX")
trap 'rm -rf -- "$WORK"' EXIT
git -C "$WORK" init -q
git -C "$WORK" remote add origin https://github.com/Lubnysash1980/CYBRA.git
git -C "$WORK" config user.name "CYBRA Oracle"
git -C "$WORK" config user.email "oracle@users.noreply.github.com"
REF=$(git -C "$WORK" ls-remote --heads origin refs/heads/oracle-logs)
if [[ -n "$REF" ]]; then
 git -C "$WORK" fetch --depth=1 origin oracle-logs
 git -C "$WORK" checkout -q -b oracle-logs FETCH_HEAD
else
 git -C "$WORK" checkout -q --orphan oracle-logs
fi
mkdir -p "$WORK/logs"
STAMP=$(date -u +%Y%m%dT%H%M%S%NZ)
python3 - "$WORK/logs/$STAMP.json" "$ROOT" <<'PY'
import json, subprocess, datetime, sys, pathlib
def run(args):
    p = subprocess.run(args, capture_output=True, text=True, timeout=20)
    return p.stdout.strip()
units = ["cybra-oracle.timer", "cybra-oracle.service", "cybra-dashboard.service", "cybra-dashboard-health.timer"]
data = {"timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat(), "commit": run(["git","-C",sys.argv[2],"rev-parse","HEAD"]), "services": {u:run(["systemctl","--user","is-active",u]) for u in units}, "interval_seconds":600,"mode":"status-only"}
p = pathlib.Path(sys.argv[1])
p.write_text(json.dumps(data, indent=2)+"\n")
for old in sorted(p.parent.glob("*.json"), reverse=True)[50:]:
    old.unlink()
PY
git -C "$WORK" add -- logs
git -C "$WORK" commit -qm "Oracle status $STAMP"
git -C "$WORK" push origin HEAD:refs/heads/oracle-logs
SYNC
chmod 700 "$BASE/init/git-sync.sh"
bash -n "$BASE/init/git-sync.sh"
cat > "$UNITS/cybra-oracle-sync.service" <<EOF
[Unit]
Description=CYBRA Oracle status sync
[Service]
Type=oneshot
ExecStart=/bin/bash $BASE/init/git-sync.sh
TimeoutStartSec=180
NoNewPrivileges=true
UMask=0077
EOF
cat > "$UNITS/cybra-oracle-sync.timer" <<'EOF'
[Unit]
Description=CYBRA Oracle sync every 600 seconds
[Timer]
OnBootSec=60s
OnUnitActiveSec=600s
AccuracySec=1s
[Install]
WantedBy=timers.target
EOF
systemctl --user daemon-reload
systemctl --user enable --now cybra-oracle-sync.timer
systemctl --user start cybra-oracle-sync.service
