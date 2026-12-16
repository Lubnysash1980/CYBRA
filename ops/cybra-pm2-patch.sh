#!/usr/bin/env bash
# Apply explicitly selected local checkouts, then launch the existing CYBRA Actions supervisor.
set -euo pipefail
umask 077
[[ $# == 4 || $# == 6 ]] || { echo 'Usage: bash ops/cybra-pm2-patch.sh HUB_DIR HUB_SHA LEDGER_DIR LEDGER_SHA [BRIDGE_DIR BRIDGE_SHA]' >&2; exit 2; }
root=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)
hub=$(cd "$1" && pwd -P); hsha=$2
ledger=$(cd "$3" && pwd -P); lsha=$4
for cmd in git bash pm2 node flock; do command -v "$cmd" >/dev/null || { echo "Missing: $cmd" >&2; exit 127; }; done
for sha in "$hsha" "$lsha"; do [[ $sha =~ ^[0-9a-f]{40}$ ]] || exit 2; done
[[ "$hub" != "$ledger" ]] || exit 2
validate() {
  [[ $(git -C "$1" rev-parse --show-toplevel) == "$1" &&
     $(git -C "$1" rev-parse HEAD) == "$2" &&
     -z $(git -C "$1" status --porcelain --untracked-files=normal) ]]
}
validate "$hub" "$hsha"; validate "$ledger" "$lsha"
bridge=''; bsha=''
if [[ $# == 6 ]]; then
  bridge=$(cd "$5" && pwd -P); bsha=$6
  [[ "$bsha" =~ ^[0-9a-f]{40}$ && "$bridge" != "$hub" ]] || exit 2
  validate "$bridge" "$bsha"
  for path in qa/ledger_source_trust.py qa/board_ledger_live_pull.py; do
    [[ -f "$bridge/$path" && ! -L "$bridge/$path" ]] || exit 2
    git -C "$bridge" ls-files --error-unmatch -- "$path" >/dev/null
  done
fi
for path in ecosystem.hub.config.cjs scripts/cybra-hub-loop.sh scripts/cybra-hub-verify.sh scripts/cybra-hub-board-check.sh; do
  [[ -f "$hub/$path" && ! -L "$hub/$path" ]] || exit 2
  git -C "$hub" ls-files --error-unmatch -- "$path" >/dev/null
done
export CYBRA_HUB_STATE="${CYBRA_HUB_STATE:-$HOME/.local/state/cybra-hub}"
[[ "$CYBRA_HUB_STATE" == /* ]] || exit 2
mkdir -p "$CYBRA_HUB_STATE"
CYBRA_HUB_STATE=$(cd "$CYBRA_HUB_STATE" && pwd -P)
case "$CYBRA_HUB_STATE/" in "$hub/"*|"$ledger/"*|"$root/"*) exit 2;; esac
if [[ -n "$bridge" ]]; then
  case "$CYBRA_HUB_STATE/" in "$bridge/"*) exit 2;; esac
fi
exec 6>"$CYBRA_HUB_STATE/pm2-patch.lock"
flock -n 6 || exit 75
# Create verified source checkpoint and publish the pinned Ledger target.
bash "$root/ops/cybra-actions-sync.sh" "$hub" "$hsha" "$ledger" "$lsha" 6>&-
# The board source is the same trusted cybra-ads checkout as Hub.
target=$(mktemp "$CYBRA_HUB_STATE/.board-target.XXXXXXXX")
bridge_target=''
trap 'rm -f -- "$target"; if [[ -n "$bridge_target" ]]; then rm -f -- "$bridge_target"; fi' EXIT
if [[ -n "$bridge" ]]; then
  bridge_target=$(mktemp "$CYBRA_HUB_STATE/.bridge-target.XXXXXXXX")
  printf '%s\n%s\n' "$bridge" "$bsha" > "$bridge_target"
  validate "$bridge" "$bsha"
fi
printf '%s\n%s\n' "$hub" "$hsha" > "$target"
validate "$hub" "$hsha"; validate "$ledger" "$lsha"
mv -T -- "$target" "$CYBRA_HUB_STATE/board-target"
# Four-argument legacy invocation preserves any previously configured Bridge.
if [[ -n "$bridge_target" ]]; then
  mv -T -- "$bridge_target" "$CYBRA_HUB_STATE/bridge-target"
fi
# Reuse the existing application name; do not start another competing supervisor.
# Do not leak our lock FD into the long-running PM2 daemon.
pm2 startOrRestart "$hub/ecosystem.hub.config.cjs" --only cybra-hub-verify --update-env 6>&-
pm2 jlist 6>&- | node -e '
let data=""; process.stdin.on("data", c => data+=c);
process.stdin.on("end", () => {
  const apps=JSON.parse(data).filter(a=>a.name==="cybra-hub-verify");
  if(apps.length!==1 || apps[0].pm2_env?.status!=="online" ||
     apps[0].pm2_env?.pm_cwd!==process.argv[1]) process.exit(1);
  console.log("PM2 supervisor online; QA and publication not yet verified.");
});' "$hub"
pm2 save 6>&-
printf 'Hub/board: %s\nLedger: %s\n' "$hsha" "$lsha"
if [[ -n "$bridge" ]]; then printf 'Signed Bridge: %s\n' "$bsha"; fi
