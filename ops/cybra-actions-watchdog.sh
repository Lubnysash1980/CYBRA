#!/usr/bin/env bash
# Device-side watchdog. Only approved, forward-only Ledger revisions are applied.
set -euo pipefail
umask 077
root=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)
state=${CYBRA_HUB_STATE:-$HOME/.local/state/cybra-hub}
[[ "$state" == /* ]] || exit 2
mkdir -p "$state"
export CYBRA_HUB_STATE="$state"
exec 7>"$state/watchdog.lock"
flock -n 7 || exit 75
log() { printf '%s %s\n' "$(date -u +%FT%TZ)" "$*"; }
# A killed activation must not be mistaken for an ordinary PM2 failure.
if [[ -e "$state/hub-activation.pending" || -L "$state/hub-activation.pending" ]]; then
  log 'Interrupted Hub activation: manual recovery required; automatic changes blocked'; exit 2
fi
# Never save an empty daemon or resurrect over a partially populated daemon.
status() {
  pm2 jlist 7>&- | node -e '
let s=""; process.stdin.on("data",c=>s+=c); process.stdin.on("end",()=>{
 const a=JSON.parse(s); if(!Array.isArray(a)) process.exit(2);
 const h=a.filter(x=>x.name==="cybra-hub-verify");
 console.log(a.length===0?"empty":h.length!==1?"conflict":h[0].pm2_env.status);
});'
}
case "$(status)" in
  empty)
    node -e 'const a=JSON.parse(require("fs").readFileSync(process.argv[1],"utf8")); if(!Array.isArray(a)||a.filter(x=>x.name==="cybra-hub-verify").length!==1) process.exit(1)' "${PM2_HOME:-$HOME/.pm2}/dump.pm2"
    pm2 resurrect 7>&- ;;
  online) ;;
  stopped|errored) pm2 restart cybra-hub-verify 7>&- ;;
  *) log 'PM2 state not safe for automatic recovery'; exit 2 ;;
esac
[[ $(status) == online ]] || { log 'Hub supervisor not online'; exit 1; }
log 'PM2 supervisor online'
[[ ${CYBRA_AUTO_LEDGER_PATCH:-1} == 1 ]] || exit 0
# The fixed, owner-controlled integration branch is an approval channel, not shell code.
sha=$(curl --fail --silent --show-error --max-time 30 --proto '=https' 'https://raw.githubusercontent.com/Lubnysash1980/CYBRA/integration/hub-ledger-actions-20261215/ops/cybra-approved-ledger.txt')
[[ $sha =~ ^[0-9a-f]{40}$ ]] || { log 'Invalid approval'; exit 2; }
mapfile -t l < "$state/ledger-target"; mapfile -t h < "$state/board-target"
[[ ${#l[@]} == 2 && ${#h[@]} == 2 && ${l[0]} == /* && ${h[0]} == /* && ${l[1]} =~ ^[0-9a-f]{40}$ && ${h[1]} =~ ^[0-9a-f]{40}$ ]] || exit 2
ledger=${l[0]}; old=${l[1]}; hub=${h[0]}; hsha=${h[1]}
[[ $sha != "$old" ]] || { log 'Ledger already at approved revision'; exit 0; }
if [[ -f "$state/rejected-ledger" && $(cat "$state/rejected-ledger") == "$sha" ]]; then log 'Previously rejected revision; new approval required'; exit 1; fi
validate() {
  local head status top
  top=$(git -C "$1" rev-parse --show-toplevel) || return 1
  head=$(git -C "$1" rev-parse HEAD) || return 1
  status=$(git -C "$1" status --porcelain --untracked-files=normal) || return 1
  [[ $top == "$1" && $head == "$2" && -z $status ]]
}
validate "$ledger" "$old"; validate "$hub" "$hsha"
# Fetch only when the approved SHA changes. Shallow history can block multi-commit jumps safely.
if ! git -C "$ledger" cat-file -e "$sha^{commit}" 2>/dev/null; then
  git -C "$ledger" fetch --no-tags --depth=2 https://github.com/Lubnysash1980/cybra-node.git "$sha"
fi
git -C "$ledger" merge-base --is-ancestor "$old" "$sha" || { log 'Non-forward or shallow ancestry; manual review required'; exit 2; }
exec 9>"$state/verification.lock"
flock -n 9 || { log 'Verification busy; defer patch'; exit 75; }
validate "$ledger" "$old"; validate "$hub" "$hsha"
[[ $(cat "$state/ledger-target") == "$(printf '%s\n%s' "$ledger" "$old")" ]] || exit 75
[[ $(cat "$state/board-target") == "$(printf '%s\n%s' "$hub" "$hsha")" ]] || exit 75
# A clean candidate is tested with the existing Termux-aware QA bridge before promotion.
rollback=0
restore() {
  if (( rollback )); then
    git -C "$ledger" checkout --detach "$old" || log 'ROLLBACK FAILED: manual recovery required'
  fi
}
trap restore EXIT
rollback=1
git -C "$ledger" checkout --detach "$sha"
if ! (cd "$hub" && CYBRA_LEDGER_REPO="$ledger" CYBRA_LEDGER_COMMIT="$sha" bash scripts/cybra-hub-ledger-check.sh) 7>&- 9>&-; then
  printf '%s\n' "$sha" > "$state/rejected-ledger"
  log 'Candidate QA failed; returning to prior revision'; exit 1
fi
# The sync script verifies checksums and publishes the next-cycle target atomically.
bash "$root/ops/cybra-actions-sync.sh" "$hub" "$hsha" "$ledger" "$sha" 7>&- 9>&-
rollback=0
rm -f -- "$state/rejected-ledger"
log "Approved Ledger patch applied: $sha"
