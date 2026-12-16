#!/usr/bin/env bash
# Explicit, pinned archive upgrade. No PM2 mutation, no Git checkout mutation.
set -euo pipefail
umask 077
BASE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)
cd "$BASE"
sha256sum -c SHA256SUMS
python3 -c 'from cryptography.hazmat.primitives.ciphers.aead import AESGCM' || { echo 'Install Python cryptography before applying patch.' >&2; exit 2; }
command -v git >/dev/null
command -v flock >/dev/null
case "${1:-}" in ''|--cron) ;; *) echo 'Usage: bash install.sh [--cron]' >&2; exit 2;; esac
D="$HOME/.local/cybra-save-restore"
S="$HOME/.local/state/cybra-save-restore"
mkdir -p "$D/releases" "$S"; chmod 700 "$D" "$S"
exec 9>"$S/controller.lock"
flock -n 9 || { echo 'CONTROLLER_BUSY: try after active backup finishes'; exit 75; }
ID=$(sha256sum SHA256SUMS | cut -c1-16)
R="$D/releases/$ID"
if [ ! -d "$R" ]; then
  T=$(mktemp -d "$D/releases/.install.XXXXXXXX")
  trap 'rm -rf -- "$T"' EXIT
  for f in cybra-controller.py cybra-autopack.py cybra-git-backup.py test_controller.py test_autopack.py cybra_discovery.py test_discovery.py README.md install.sh SHA256SUMS; do cp -- "$BASE/$f" "$T/$f"; done
  (cd "$T" && sha256sum -c SHA256SUMS)
  mv -- "$T" "$R"
else
  (cd "$R" && sha256sum -c SHA256SUMS)
  cmp -s "$BASE/SHA256SUMS" "$R/SHA256SUMS" || exit 2
fi
# Keep previous code release, switch symlink atomically. Existing state/key stays.
P="$D/.current.$$"
ln -s "releases/$ID" "$P"
mv -Tf -- "$P" "$D/current"
cat > "$D/.run.$$" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
D="$HOME/.local/cybra-save-restore"
exec python3 "$D/current/cybra-controller.py" "$@"
EOF
chmod 700 "$D/.run.$$"
mv -f -- "$D/.run.$$" "$D/run.sh"
flock -u 9
if [ ! -e "$S/config.enc" ]; then
  bash "$D/run.sh" init --root "$HOME"
fi
# Add a private local slot once. Do not recreate a missing removable mount.
if ! bash "$D/run.sh" status | python3 -c 'import json,sys;sys.exit(0 if any(x["slot"]=="device" for x in json.load(sys.stdin)["slots"]) else 1)'; then
  mkdir -p "$HOME/cybra-encrypted-vault"
  bash "$D/run.sh" add device "$HOME/cybra-encrypted-vault" --hours 2
fi
if [ "${1:-}" = --cron ]; then
  command -v crontab >/dev/null || { echo 'Install cronie before enabling Cron'; exit 2; }
  C=$(mktemp -d "$D/.cron.XXXXXXXX")
  trap 'rm -rf -- "$C"' EXIT
  if ! crontab -l > "$C/old" 2> "$C/err"; then
    if ! grep -qi 'no crontab' "$C/err"; then cat "$C/err" >&2; exit 2; fi
    : > "$C/old"
  fi
  # Preserve all unrelated entries; replace only our uniquely marked entry.
  awk '!/#[[:space:]]*CYBRA_ENCRYPTED_BACKUP_V2[[:space:]]*$/' "$C/old" > "$C/new"
  BASH_BIN=$(command -v bash)
  PY_BIN=$(command -v python3)
  printf '* * * * * %s -c '\''export PATH="%s:$PATH"; exec "%s/run.sh" tick'\'' >/dev/null 2>&1 # CYBRA_ENCRYPTED_BACKUP_V2\n' "$BASH_BIN" "$(dirname "$PY_BIN")" "$D" >> "$C/new"
  # Avoid replacing a crontab concurrently edited by another installer.
  if ! crontab -l > "$C/current" 2> "$C/err"; then
    grep -qi 'no crontab' "$C/err" || exit 2
    : > "$C/current"
  fi
  cmp -s "$C/old" "$C/current" || { echo 'Cron changed concurrently; retry'; exit 75; }
  crontab "$C/new"
  echo 'CRON_INSTALLED: controller checks due slots once per minute; each slot waits 2-3h after its cycle.'
fi
printf 'PATCH_INSTALLED=%s\n' "$R"
