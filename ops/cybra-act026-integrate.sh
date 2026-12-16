#!/usr/bin/env bash
set -Eeuo pipefail
umask 077
phase=START
trap 'rc=$?; printf "ACT026_BLOCKED phase=%s line=%s exit=%s\n" "$phase" "$LINENO" "$rc" >&2; exit "$rc"' ERR
fail() { printf 'ACT026_BLOCKED %s\n' "$1" >&2; exit 2; }
step() { phase=$1; printf 'ACT026_STEP %s\n' "$phase"; }
step ENVIRONMENT
for cmd in git bash node pm2 flock stat mktemp cmp sha256sum sed dirname tail; do command -v "$cmd" >/dev/null || fail "MISSING_$cmd"; done
H=ef57427ed6322a90d775e2c44263065df66d4527
L=f40d09d1d55bd44c23f68c04162232ca5c5008aa
B=f6ddf42f52b4324819d7b0a78c5d94e35b3ad1b2
HR=integration/board-hub-ledger-release-20261216
LR=integration/act026-ledger-qa-baseline
S=${CYBRA_HUB_STATE:-$HOME/.local/state/cybra-hub}
[[ -d "$S" && ! -L "$S" ]] || fail STATE_DIRECTORY_MISSING_OR_UNSAFE
S=$(cd "$S" && pwd -P)
[[ $(stat -c %u "$S") == "$(id -u)" ]] || fail STATE_OWNER_MISMATCH
# The directory holds local private targets; safely tighten permissions for its owner.
if [[ $(stat -c %a "$S") != 700 ]]; then chmod 700 "$S"; fi
[[ $(stat -c %a "$S") == 700 ]] || fail STATE_MODE_INVALID
step STATE
exec 6>"$S/act026-install.lock"
flock -n 6 || { echo ACT026_BUSY; exit 75; }
[[ ! -e "$S/hub-activation.pending" && ! -L "$S/hub-activation.pending" ]] || fail ACTIVATION_PENDING
for f in board-target ledger-target; do [[ -f "$S/$f" && ! -L "$S/$f" ]] || fail "MISSING_OR_UNSAFE_$f"; done
mapfile -t h < "$S/board-target"
mapfile -t l < "$S/ledger-target"
[[ ${#h[@]} == 2 && ${#l[@]} == 2 ]] || fail TARGET_FORMAT_INVALID
[[ ${h[1]} =~ ^[0-9a-f]{40}$ && ${l[1]} =~ ^[0-9a-f]{40}$ ]] || fail TARGET_SHA_INVALID
OLD_L=${l[1]}
if [[ -n ${PREFIX:-} && -x "$HOME/.local/cybra-node24$PREFIX/bin/node" ]]; then
  export PATH="$HOME/.local/cybra-node24$PREFIX/bin:$PATH"
fi
step NODE_RUNTIME
[[ $(node -p 'process.versions.node.split(".")[0]') == 24 ]] || { echo NODE24_REQUIRED; exit 2; }
step PM2_CONTROLLER
pm2 jlist | node -e 'let s="";process.stdin.on("data",x=>s+=x);process.stdin.on("end",()=>{let a=JSON.parse(s);for(let n of ["cybra-hub-verify","cybra-actions-autopatch"]){let p=a.filter(x=>x.name===n&&x.pm2_env.status==="online");if(p.length!==1||a.filter(x=>x.name===n).length!==1)process.exit(2)}})' || { echo EXISTING_PM2_ACTIONS_REQUIRED; exit 2; }
repo_check() {
  local p=$1 n=$2 o
  [[ "$p" == /* && $(git -C "$p" rev-parse --show-toplevel) == "$p" ]] || return 2
  o=$(git -C "$p" remote get-url origin) || return 2
  case "$o" in https://github.com/Lubnysash1980/"$n"|https://github.com/Lubnysash1980/"$n".git|git@github.com:Lubnysash1980/"$n".git) ;; *) return 2;; esac
}
step SOURCE_REPOSITORIES
repo_check "${h[0]}" cybra-ads || fail BOARD_REPOSITORY_INVALID
repo_check "${l[0]}" cybra-node || fail LEDGER_REPOSITORY_INVALID
[[ $(git -C "${h[0]}" rev-parse HEAD) == "${h[1]}" && $(git -C "${l[0]}" rev-parse HEAD) == "$OLD_L" ]]
D=$(mktemp -d "$S/act026.XXXXXXXX")
echo "ACT026_EVIDENCE=$D"
checkout() {
  local repo=$1 ref=$2 sha=$3 dest=$4
  step "FETCH_$ref"
  GIT_TERMINAL_PROMPT=0 git -C "$repo" -c core.hooksPath=/dev/null fetch --no-tags origin "refs/heads/$ref"
  [[ $(git -C "$repo" rev-parse FETCH_HEAD) == "$sha" ]]
  git -C "$repo" -c core.hooksPath=/dev/null worktree add --detach "$dest" "$sha"
}
checkout "${h[0]}" "$HR" "$H" "$D/board"
checkout "${l[0]}" "$LR" "$L" "$D/ledger"
# Accept a previously pinned Ledger baseline only when the independently pinned QA revision is a forward update.
git -C "${l[0]}" merge-base --is-ancestor "$OLD_L" "$L" || fail NONFORWARD_LEDGER_QA
printf 'ACT026_LEDGER_BASELINE %s -> %s\n' "$OLD_L" "$L"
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
step INTEGRATION_PREFLIGHT
# Preserve failure evidence while reporting only fixed, nonsecret status values.
preflight_rc=0
(cd "$D/board" && CYBRA_HUB_STATE="$D/state" CYBRA_LEDGER_QA_STATE="$D/ledger-state" bash scripts/cybra-hub-verify.sh) >"$D/preflight.log" 2>&1 || preflight_rc=$?
run=
sha=
rc=
if [[ -s "$D/preflight.log" ]]; then
  read -r sha rc run < <(tail -n 1 "$D/preflight.log") || true
fi
if [[ "$run" == "$D/state/run."* && "$(dirname "$run")" == "$D/state" && -d "$run" && ! -L "$run" && -f "$run/manifest" && ! -L "$run/manifest" ]]; then
  for key in hub_exit ledger_status ledger_exit board_status board_exit bridge_status bridge_exit golden_status golden_exit; do
    value=$(sed -n "s/^$key=//p" "$run/manifest")
    if [[ "$value" =~ ^([0-9]{1,3}|[A-Z_]{1,40})$ ]]; then
      printf 'ACT026_RESULT %s=%s\n' "$key" "$value"
    fi
  done
fi
if (( preflight_rc != 0 )); then
  printf 'ACT026_BLOCKED INTEGRATION_PREFLIGHT exit=%s\n' "$preflight_rc" >&2
  exit "$preflight_rc"
fi
[[ "$sha" == "$H" && "$rc" == 0 && "$run" == "$D/state/run."* && "$(dirname "$run")" == "$D/state" && -d "$run" && ! -L "$run" ]] || fail PREFLIGHT_RECEIPT_INVALID
for f in test.log ledger.log board.log bridge.log bridge-audit.log golden.log manifest SHA256SUMS; do [[ -f "$run/$f" && ! -L "$run/$f" ]]; done
(cd "$run" && sha256sum test.log ledger.log board.log bridge.log bridge-audit.log golden.log manifest | cmp -s - SHA256SUMS)
for line in "commit=$H" "ledger_commit=$L" "bridge_commit=$B" exit_code=0 hub_exit=0 ledger_status=OFFLINE_PASS ledger_exit=0 board_status=LOCAL_GATE_PASS board_exit=0 bridge_status=FIXTURE_PASS bridge_exit=0 production_ready=false board_published=false golden_smart_dump=NOT_PROMOTED; do grep -Fxq "$line" "$run/manifest"; done
if [[ -f "$D/state/golden-target" ]]; then
  grep -Fxq golden_status=VERIFIED_FILE_INTEGRITY "$run/manifest" && grep -Fxq golden_exit=0 "$run/manifest" || fail GOLDEN_EVIDENCE_INVALID
else
  grep -Fxq golden_status=NOT_CONFIGURED "$run/manifest" && grep -Fxq golden_exit=3 "$run/manifest" || fail GOLDEN_EVIDENCE_INVALID
fi
[[ ! -e "$S/hub-activation.pending" && ! -L "$S/hub-activation.pending" ]]
[[ $(cat "$S/board-target") == "$(printf '%s\n%s' "${h[0]}" "${h[1]}")" && $(cat "$S/ledger-target") == "$(printf '%s\n%s' "${l[0]}" "$OLD_L")" ]]
[[ ! -L "$RULE" ]]
if [[ -f "$D/previous-autopatch-target" ]]; then cmp -s "$RULE" "$D/previous-autopatch-target"; else [[ ! -e "$RULE" ]]; fi
step PUBLISH_ACTIONS_TARGET
# The controller holds autopatch.lock for its entire lifetime, including sleep.
# Do not acquire that lock here. Publish the rule atomically; a cycle reads a complete file.
[[ ! -e "$S/hub-activation.pending" && ! -L "$S/hub-activation.pending" ]] || fail ACTIVATION_PENDING
if [[ -f "$D/previous-autopatch-target" ]]; then cmp -s "$RULE" "$D/previous-autopatch-target" || fail RULE_CHANGED; else [[ ! -e "$RULE" && ! -L "$RULE" ]] || fail RULE_CHANGED; fi
T=$(mktemp "$S/.autopatch-target.XXXXXXXX")
trap 'rm -f -- "$T"' EXIT
printf '%s\n' "${h[0]}" "$HR" "$H" "${l[0]}" "$LR" "$L" "${l[0]}" main "$B" > "$T"
chmod 600 "$T"
mv -T -- "$T" "$RULE"
echo ACT026_PREFLIGHT_PASS_ACTIONS_TARGET_INSTALLED
echo 'Rule installed; PM2 apply and activation are not yet verified.'
