#!/usr/bin/env bash
# Activate only a staged, explicitly approved Hub revision; rollback on failure.
set -euo pipefail
umask 077
[[ $# == 1 && $1 =~ ^[0-9a-f]{40}$ ]] || exit 2
sha=$1
state=${CYBRA_HUB_STATE:-$HOME/.local/state/cybra-hub}
[[ "$state" == /* && -d "$state" && ! -L "$state" ]] || exit 2
state=$(cd "$state" && pwd -P); export CYBRA_HUB_STATE="$state"
exec 7>"$state/watchdog.lock"; flock -n 7 || exit 75
exec 9>"$state/verification.lock"; flock -n 9 || exit 75
[[ ! -e "$state/hub-activation.pending" && ! -L "$state/hub-activation.pending" ]] || { echo 'Interrupted activation; manual recovery required'; exit 2; }
[[ -f "$state/board-target" && ! -L "$state/board-target" ]] || exit 2
mapfile -t h < "$state/board-target"
[[ ${#h[@]} == 2 && ${h[0]} == /* && ${h[1]} =~ ^[0-9a-f]{40}$ ]] || exit 2
hub=${h[0]}; old=${h[1]}
clean() {
  local top head changes
  top=$(git -C "$hub" rev-parse --show-toplevel) && head=$(git -C "$hub" rev-parse HEAD) && changes=$(git -C "$hub" status --porcelain --untracked-files=normal) || return 1
  [[ $top == "$hub" && $head == "$1" && -z $changes ]]
}
clean "$old" || exit 2
approved=$(curl --fail --silent --show-error --max-time 30 --proto '=https' 'https://raw.githubusercontent.com/Lubnysash1980/CYBRA/integration/hub-ledger-actions-20261215/ops/cybra-approved-hub.txt')
[[ $approved == "$sha" ]] || exit 2
[[ $sha != "$old" ]] || { echo 'Hub already at approved revision'; exit 0; }
[[ ! -f "$state/rejected-hub" || $(cat "$state/rejected-hub") != "$sha" ]] || exit 2
candidate="$state/hub-candidates/$sha"
for d in "$candidate" "$candidate/release"; do [[ -d "$d" && ! -L "$d" ]] || exit 2; done
(
  cd "$candidate"
  for f in manifest SHA256SUMS release/manifest release/SHA256SUMS release/build.log release/cybra-sites-board.tar.gz; do [[ -f "$f" && ! -L "$f" ]] || exit 2; done
  [[ $(cat manifest) == "$(printf 'base=%s\ncandidate=%s\nstatus=STAGED_ONLY\n' "$old" "$sha")" ]] || exit 2
  [[ $(sha256sum manifest) == "$(cat SHA256SUMS)" ]] || exit 2
  cd release
  [[ $(cat manifest) == "$(printf 'git_sha=%s\nstatus=LOCAL_GATE_PASS\npublished=false\n' "$sha")" ]] || exit 2
  sums=$(sha256sum cybra-sites-board.tar.gz build.log manifest)
  [[ $sums == "$(cat SHA256SUMS)" ]]
) || exit 2
git -C "$hub" merge-base --is-ancestor "$old" "$sha" || exit 2
if [[ -n ${PREFIX:-} && -x "$HOME/.local/cybra-node24$PREFIX/bin/node" ]]; then export PATH="$HOME/.local/cybra-node24$PREFIX/bin:$PATH"; fi
[[ $(node -p 'process.versions.node.split(".")[0]') == 24 ]] || exit 2
online() {
  pm2 jlist 7>&- 9>&- | node -e 'let s="";process.stdin.on("data",c=>s+=c);process.stdin.on("end",()=>{const a=JSON.parse(s).filter(x=>x.name==="cybra-hub-verify");if(a.length!==1||a[0].pm2_env.status!=="online"||a[0].pm2_env.pm_cwd!==process.argv[1])process.exit(1)})' "$hub"
}
point() {
  local t
  t=$(mktemp "$state/.board-target.XXXXXXXX") || return 1
  printf '%s\n%s\n' "$hub" "$1" > "$t" && mv -T -- "$t" "$state/board-target"
}
start() { pm2 startOrRestart "$hub/ecosystem.hub.config.cjs" --only cybra-hub-verify --update-env 7>&- 9>&- && online; }
online || exit 2
# Journal remains if killed or if rollback fails. Do not automatically retry an interrupted transaction.
printf '%s\n%s\n%s\n' "$hub" "$old" "$sha" > "$state/hub-activation.pending"
rollback() {
  rc=$?
  trap - EXIT INT TERM
  if (( rc == 0 )); then return; fi
  set +e
  flock -x 9
  if pm2 stop cybra-hub-verify 7>&- 9>&- && git -C "$hub" checkout --no-overwrite-ignore --detach "$old" && point "$old" && start && pm2 save 7>&- 9>&-; then
    printf '%s\n' "$sha" > "$state/rejected-hub"
    rm -f -- "$state/hub-activation.pending"
    echo 'Hub rollback complete' >&2
  else
    echo 'Hub rollback failed; inspect hub-activation.pending' >&2
  fi
  exit "$rc"
}
trap rollback EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
pm2 stop cybra-hub-verify 7>&- 9>&-
clean "$old"
git -C "$hub" checkout --no-overwrite-ignore --detach "$sha"
clean "$sha"
point "$sha"
# Keep the old supervisor stopped during the candidate's actual offline cycle.
flock -u 9
result=$(cd "$hub" && timeout 7200 bash scripts/cybra-hub-verify.sh 7>&- 9>&-)
flock -x 9
[[ $result == "$sha 0 $state/run."* && $result != *$'\n'* ]] || exit 2
run=${result#"$sha 0 "}
[[ $(dirname "$run") == "$state" && -d "$run" && ! -L "$run" ]] || exit 2
# New candidates include signed Bridge and read-only Golden evidence. Never
# accept the legacy four-file layout for a candidate that declares these lanes.
evidence=(test.log ledger.log board.log manifest)
if git -C "$hub" cat-file -e "$sha:scripts/ledger-bridge.mjs" 2>/dev/null; then
  evidence=(test.log ledger.log board.log bridge.log bridge-audit.log golden.log manifest)
  [[ -f "$run/manifest" && ! -L "$run/manifest" ]] || exit 2
  [[ -f "$state/bridge-target" && ! -L "$state/bridge-target" ]] || exit 2
  mapfile -t bridge < "$state/bridge-target"
  [[ ${#bridge[@]} == 2 && ${bridge[0]} == /* && ${bridge[1]} =~ ^[0-9a-f]{40}$ ]] || exit 2
  [[ $(git -C "${bridge[0]}" rev-parse --show-toplevel) == "${bridge[0]}" &&
     $(git -C "${bridge[0]}" rev-parse HEAD) == "${bridge[1]}" ]] || exit 2
  for line in "bridge_commit=${bridge[1]}" 'bridge_status=FIXTURE_PASS' 'bridge_exit=0' 'golden_smart_dump=NOT_PROMOTED'; do
    grep -Fxq -- "$line" "$run/manifest" || exit 2
  done
  if [[ -e "$state/golden-target" || -L "$state/golden-target" ]]; then
    grep -Fxq 'golden_status=VERIFIED_FILE_INTEGRITY' "$run/manifest" &&
      grep -Fxq 'golden_exit=0' "$run/manifest" || exit 2
  else
    grep -Fxq 'golden_status=NOT_CONFIGURED' "$run/manifest" &&
      grep -Fxq 'golden_exit=3' "$run/manifest" || exit 2
  fi
fi
for f in "${evidence[@]}" SHA256SUMS; do [[ -f "$run/$f" && ! -L "$run/$f" ]] || exit 2; done
(cd "$run" && [[ $(sha256sum "${evidence[@]}") == "$(cat SHA256SUMS)" ]]) || exit 2
mapfile -t l < "$state/ledger-target"
[[ ${#l[@]} == 2 && ${l[1]} =~ ^[0-9a-f]{40}$ ]] || exit 2
for line in "commit=$sha" 'exit_code=0' 'hub_exit=0' "ledger_commit=${l[1]}" 'ledger_status=OFFLINE_PASS' 'ledger_exit=0' 'board_status=LOCAL_GATE_PASS' 'board_exit=0' 'board_published=false' 'production_ready=false'; do
  grep -Fxq -- "$line" "$run/manifest" || exit 2
done
clean "$sha"
start
pm2 save 7>&- 9>&-
rm -f -- "$state/hub-activation.pending"
trap - EXIT INT TERM
printf 'Hub activated: %s; local QA passed; not published\n' "$sha"
