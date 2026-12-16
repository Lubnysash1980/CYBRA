#!/usr/bin/env bash
# Stage an approved Hub revision. Never change the active checkout or PM2.
set -euo pipefail
umask 077
fail() { printf 'Hub staging blocked: %s\n' "$*" >&2; exit 2; }
state=${CYBRA_HUB_STATE:-$HOME/.local/state/cybra-hub}
[[ "$state" == /* && -d "$state" && ! -L "$state" ]] || fail 'invalid state directory'
state=$(cd "$state" && pwd -P)
exec 7>"$state/watchdog.lock"; flock -n 7 || { echo 'Hub staging deferred: watchdog busy'; exit 75; }
[[ ! -e "$state/hub-activation.pending" && ! -L "$state/hub-activation.pending" ]] || fail 'interrupted activation'
[[ -f "$state/board-target" && ! -L "$state/board-target" ]] || fail 'missing or unsafe board-target'
mapfile -t h < "$state/board-target"
[[ ${#h[@]} == 2 && ${h[0]} == /* && ${h[1]} =~ ^[0-9a-f]{40}$ ]] || fail 'invalid board-target format'
hub=${h[0]}; old=${h[1]}
export GIT_OPTIONAL_LOCKS=0
top=$(git -C "$hub" rev-parse --show-toplevel) || fail 'cannot read Hub checkout'
[[ "$top" == "$hub" ]] || fail 'checkout path mismatch'
head=$(git -C "$hub" rev-parse HEAD) || fail 'cannot read Hub HEAD'
[[ "$head" == "$old" ]] || fail 'Hub HEAD differs from board-target'
sha=$(curl --fail --silent --show-error --max-time 30 --proto '=https' 'https://raw.githubusercontent.com/Lubnysash1980/CYBRA/integration/hub-ledger-actions-20261215/ops/cybra-approved-hub.txt') || fail 'approval download failed'
[[ $sha =~ ^[0-9a-f]{40}$ ]] || fail 'invalid approved SHA'
if [[ $sha == "$old" ]]; then
  changes=$(git -C "$hub" status --porcelain --untracked-files=normal) || fail 'cannot inspect Hub checkout'
  if [[ -z "$changes" ]]; then echo 'Hub already at approved revision'; exit 0; fi
  if git -C "$hub" diff --quiet && git -C "$hub" diff --cached --quiet; then
    echo 'Hub already at approved revision; untracked files present; new staging requires clean checkout'
    exit 0
  fi
  fail 'tracked changes present; no update applied'
fi
exec 9>"$state/verification.lock"; flock -n 9 || { echo 'Hub staging deferred: verification busy'; exit 75; }
[[ $(cat "$state/board-target") == "$(printf '%s\n%s' "$hub" "$old")" ]] || { echo 'Hub staging deferred: target changed'; exit 75; }
[[ $(git -C "$hub" rev-parse HEAD) == "$old" ]] || fail 'Hub HEAD changed'
changes=$(git -C "$hub" status --porcelain --untracked-files=normal) || fail 'cannot inspect Hub checkout'
[[ -z "$changes" ]] || fail 'checkout not clean; no candidate staged'
[[ ! -f "$state/rejected-hub" || $(cat "$state/rejected-hub") != "$sha" ]] || fail 'rejected Hub revision; new approval required'
# Use the isolated Termux Node 24 installation if available.
if [[ -n ${PREFIX:-} && -x "$HOME/.local/cybra-node24$PREFIX/bin/node" ]]; then
  export PATH="$HOME/.local/cybra-node24$PREFIX/bin:$PATH"
fi
mkdir -p "$state/hub-candidates"
final="$state/hub-candidates/$sha"
[[ ! -L "$final" ]] || exit 2
verify_release() (
  cd "$1" || exit 2
  for name in manifest SHA256SUMS cybra-sites-board.tar.gz build.log; do
    [[ -f "$name" && ! -L "$name" ]] || exit 2
  done
  [[ $(cat manifest) == "$(printf 'git_sha=%s\nstatus=LOCAL_GATE_PASS\npublished=false\n' "$sha")" ]] || exit 2
  local sums
  sums=$(sha256sum cybra-sites-board.tar.gz build.log manifest) || exit 2
  [[ $sums == "$(cat SHA256SUMS)" ]]
)
if [[ -d "$final" ]]; then
  (cd "$final" && [[ -f manifest && ! -L manifest && -f SHA256SUMS && ! -L SHA256SUMS && -d release && ! -L release ]] && [[ $(cat manifest) == "$(printf 'base=%s\ncandidate=%s\nstatus=STAGED_ONLY\n' "$old" "$sha")" ]] && [[ $(sha256sum manifest) == "$(cat SHA256SUMS)" ]]) || exit 2
  verify_release "$final/release" || exit 2
  echo 'Hub candidate already staged; activation requires separate gate'; exit 0
fi
# A bounded history window handles batched releases without a full repository clone.
# Even if the candidate object already exists, its shallow history may be incomplete.
if ! git -C "$hub" cat-file -e "$sha^{commit}" 2>/dev/null ||
   ! git -C "$hub" merge-base --is-ancestor "$old" "$sha"; then
  GIT_TERMINAL_PROMPT=0 git -C "$hub" fetch --no-tags --depth=32 https://github.com/Lubnysash1980/cybra-ads.git "$sha" 7>&- 9>&-
fi
git -C "$hub" merge-base --is-ancestor "$old" "$sha" || { echo 'Non-forward or shallow ancestry; manual review required'; exit 2; }
[[ $(node -p 'process.versions.node.split(".")[0]') == 24 ]] || { echo 'Node 24 required'; exit 2; }
work=$(mktemp -d "$state/hub-candidates/.stage.XXXXXXXX")
cleanup() {
  if [[ -e "$work/source/.git" ]]; then
    git -C "$hub" worktree remove --force "$work/source" || { echo 'Candidate cleanup failed; inspect temporary worktree' >&2; return; }
  fi
  rm -rf -- "$work"
}
trap cleanup EXIT
# Use a private worktree of the exact candidate, not the live working tree or ENV files.
git -C "$hub" -c core.hooksPath=/dev/null worktree add --quiet --detach "$work/source" "$sha"
[[ $(git -C "$work/source" rev-parse HEAD) == "$sha" ]] || exit 2
# Use the already-installed release gate, not a candidate-provided launcher.
if ! CYBRA_HUB_STATE="$work/evidence" bash "$hub/scripts/cybra-hub-board-release.sh" "$work/source" "$sha" 7>&- 9>&-; then
  echo 'Hub candidate failed local release gate; active Hub untouched'; exit 1
fi
# Check the actual package and exact candidate SHA before recording the result.
shopt -s nullglob
candidates=("$work/evidence/releases/"candidate.*)
[[ ${#candidates[@]} == 1 ]] || exit 2
c=${candidates[0]}
[[ -d "$c" && ! -L "$c" ]] || exit 2
verify_release "$c" || exit 2
mkdir "$work/result"
printf 'base=%s\ncandidate=%s\nstatus=STAGED_ONLY\n' "$old" "$sha" > "$work/result/manifest"
(cd "$work/result" && sha256sum manifest > SHA256SUMS)
# Keep verified release evidence, not node_modules or the temporary clone.
mv -- "$c" "$work/result/release"
mv -T -- "$work/result" "$final"
printf 'Hub candidate staged: %s; active Hub unchanged\n' "$sha"
