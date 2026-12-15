#!/usr/bin/env bash
# Install a dedicated Termux:Boot entry; do not modify other boot scripts or PM2.
set -euo pipefail
umask 077
: "${PREFIX:?Termux PREFIX required}"
control="$HOME/.local/cybra-actions-control"
[[ -f "$control/run.sh" && ! -L "$control/run.sh" ]] || { echo 'Install CYBRA Actions watchdog first' >&2; exit 2; }
for cmd in crond flock pgrep termux-wake-lock; do command -v "$cmd" >/dev/null; done
boot="$HOME/.termux/boot"
mkdir -p "$boot"
target="$boot/90-cybra-actions"
[[ ! -L "$target" ]] || exit 2
tmp=$(mktemp "$HOME/.termux/.cybra-boot.XXXXXXXX")
trap 'rm -f -- "$tmp"' EXIT
{
  printf '#!%s/bin/bash\n' "$PREFIX"
  printf 'set -euo pipefail\numask 077\n'
  for key in HOME PREFIX PATH TMPDIR PM2_HOME LD_PRELOAD LD_LIBRARY_PATH ANDROID_ROOT ANDROID_DATA ANDROID_RUNTIME_ROOT ANDROID_ART_ROOT ANDROID_I18N_ROOT ANDROID_TZDATA_ROOT; do
    if [[ -v "$key" ]]; then printf 'export %s=%q\n' "$key" "${!key}"; fi
  done
  printf 'D=%q\n' "$control"
  cat <<'BOOT'
exec >>"$D/boot.log" 2>&1
exec 8>"$D/boot.lock"
flock -n 8 || exit 0
printf '%s CYBRA boot recovery\n' "$(date -u +%FT%TZ)"
termux-wake-lock 8>&-
pgrep -x crond >/dev/null || crond 8>&-
# Recover existing PM2 state only; cron handles approved updates separately.
CYBRA_AUTO_LEDGER_PATCH=0 bash "$D/run.sh" 8>&-
BOOT
} > "$tmp"
bash -n "$tmp"
chmod 700 "$tmp"
mv -T -- "$tmp" "$target"
printf 'Installed %s\n' "$target"
