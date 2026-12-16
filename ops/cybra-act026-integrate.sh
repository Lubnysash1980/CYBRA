#!/usr/bin/env bash
set -euo pipefail
umask 077
H=ef57427ed6322a90d775e2c44263065df66d4527
L=f40d09d1d55bd44c23f68c04162232ca5c5008aa
B=f6ddf42f52b4324819d7b0a78c5d94e35b3ad1b2
HR=integration/board-hub-ledger-release-20261216
LR=integration/act026-ledger-qa-baseline
S=${CYBRA_HUB_STATE:-$HOME/.local/state/cybra-hub}
[[ -d "$S" && ! -L "$S" ]]
S=$(cd "$S" && pwd -P)
[[ $(stat -c '%u:%a' "$S") == "$(id -u):700" ]]
exec 6>"$S/act026-install.lock"
flock -n 6 || { echo ACT026_BUSY; exit 75; }
[[ ! -e "$S/hub-activation.pending" && ! -L "$S/hub-activation.pending" ]]
for f in board-target ledger-target; do [[ -f "$S/$f" && ! -L "$S/$f" ]]; done
mapfile -t h < "$S/board-target"
mapfile -t l < "$S/ledger-target"
[[ ${#h[@]} == 2 && ${#l[@]} == 2 ]]
[[ ${l[1]} == "$L" ]] || { echo ACT026_LEDGER_BASELINE_DIFFERS; exit 2; }
if [[ -n ${PREFIX:-} && -x "$HOME/.local/cybra-node24$PREFIX/bin/node" ]]; then
  export PATH="$HOME/.local/cybra-node24$PREFIX/bin:$PATH"
fi
[[ $(node -p 'process.versions.node.split(".")[0]') == 24 ]] || { echo NODE24_REQUIRED; exit 2; }
pm2 jlist | node -e 'let s="";process.stdin.on("data",x=>s+=x);process.stdin.on("end",()=>{let a=JSON.parse(s);for(let n of ["cybra-hub-verify","cybra-actions-autopatch"]){let p=a.filter(x=>x.name===n&&x.pm2_env.status==="online");if(p.length!==1||a.filter(x=>x.name===n).length!==1)process.exit(2)}})' || { echo EXISTING_PM2_ACTIONS_REQUIRED; exit 2; }
repo_check() {
  local p=$1 n=$2 o
  [[ "$p" == /* && $(git -C "$p" rev-parse --show-toplevel) == "$p" ]]
  o=$(git -C "$p" remote get-url origin)
  case "$o" in https://github.com/Lubnysash1980/"$n"|https://github.com/Lubnysash1980/"$n".git|git@github.com:Lubnysash1980/"$n".git) ;; *) return 2;; esac
}
repo_check "${h[0]}" cybra-ads
repo_check "${l[0]}" cybra-node
[[ $(git -C "${h[0]}" rev-parse HEAD) == "${h[1]}" && $(git -C "${l[0]}" rev-parse HEAD) == "$L" ]]
D=$(mktemp -d "$S/act026.XXXXXXXX")
echo "ACT026_EVIDENCE=$D"
checkout() {
  local repo=$1 ref=$2 sha=$3 dest=$4
  git -C "$repo" -c core.hooksPath=/dev/null fetch --no-tags origin "refs/heads/$ref"
  [[ $(git -C "$repo" rev-parse FETCH_HEAD) == "$sha" ]]
  git -C "$repo" -c core.hooksPath=/dev/null worktree add --detach "$dest" "$sha"
}
checkout "${h[0]}" "$HR" "$H" "$D/board"
checkout "${l[0]}" "$LR" "$L" "$D/ledger"
checkout "${l[0]}" main "$B" "$D/bridge"
git -C "${h[0]}" merge-base --is-ancestor "${h[1]}" "$H" || { echo ACT026_NONFORWARD_BOARD; exit 2; }
mkdir -m 700 "$D/state" "$D/ledger-state"
printf '%s\n%s\n' "$D/board" "$H" > "$D/state/board-target"
printf '%s\n%s\n' "$D/ledger" "$L" > "$D/state/ledger-target"
printf '%s\n%s\n' "$D/bridge" "$B" > "$D/state/bridge-target"
if [[ -e "$S/golden-target" || -L "$S/golden-target" ]]; then
  [[ -f "$S/golden-target" && ! -L "$S/golden-target" ]]
  cp "$S/golden-target" "$D/state/golden-target"
fi
# Snapshot original rule before preflight; refuse concurrent configuration changes.
RULE="$S/autopatch-target"
[[ ! -L "$RULE" ]]
if [[ -e "$RULE" ]]; then [[ -f "$RULE" ]]; cp "$RULE" "$D/previous-autopatch-target"; fi
(cd "$D/board" && CYBRA_HUB_STATE="$D/state" CYBRA_LEDGER_QA_STATE="$D/ledger-state" bash scripts/cybra-hub-verify.sh) | tee "$D/preflight.log"
read -r sha rc run < <(tail -n 1 "$D/preflight.log")
[[ "$sha" == "$H" && "$rc" == 0 && "$run" == "$D/state/run."* && -d "$run" && ! -L "$run" ]]
for f in test.log ledger.log board.log bridge.log bridge-audit.log golden.log manifest SHA256SUMS; do [[ -f "$run/$f" && ! -L "$run/$f" ]]; done
(cd "$run" && sha256sum test.log ledger.log board.log bridge.log bridge-audit.log golden.log manifest | cmp -s - SHA256SUMS)
for line in "commit=$H" "ledger_commit=$L" "bridge_commit=$B" exit_code=0 hub_exit=0 ledger_status=OFFLINE_PASS board_status=LOCAL_GATE_PASS bridge_status=FIXTURE_PASS bridge_exit=0 production_ready=false board_published=false golden_smart_dump=NOT_PROMOTED; do grep -Fxq "$line" "$run/manifest"; done
if [[ -f "$D/state/golden-target" ]]; then grep -Fxq golden_status=VERIFIED_FILE_INTEGRITY "$run/manifest"; fi
[[ ! -e "$S/hub-activation.pending" && ! -L "$S/hub-activation.pending" ]]
[[ $(cat "$S/board-target") == "$(printf '%s\n%s' "${h[0]}" "${h[1]}")" && $(cat "$S/ledger-target") == "$(printf '%s\n%s' "${l[0]}" "$L")" ]]
[[ ! -L "$RULE" ]]
if [[ -f "$D/previous-autopatch-target" ]]; then cmp -s "$RULE" "$D/previous-autopatch-target"; else [[ ! -e "$RULE" ]]; fi
T=$(mktemp "$S/.autopatch-target.XXXXXXXX")
trap 'rm -f -- "$T"' EXIT
printf '%s\n' "${h[0]}" "$HR" "$H" "${l[0]}" "$LR" "$L" "${l[0]}" main "$B" > "$T"
chmod 600 "$T"
mv -T -- "$T" "$RULE"
echo ACT026_PREFLIGHT_PASS_ACTIONS_TARGET_INSTALLED
echo 'Existing PM2 Actions will apply the pinned candidate on its next cycle; activation is separate.'
