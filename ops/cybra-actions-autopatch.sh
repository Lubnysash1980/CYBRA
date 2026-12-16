#!/usr/bin/env bash
# Dedicated branch controller; it delegates execution to the existing Hub runner.
set -euo pipefail
umask 077
root=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)
export CYBRA_HUB_STATE="${CYBRA_HUB_STATE:-$HOME/.local/state/cybra-hub}"
[[ "$CYBRA_HUB_STATE" == /* ]] || exit 2
mkdir -p "$CYBRA_HUB_STATE"
CYBRA_HUB_STATE=$(cd "$CYBRA_HUB_STATE" && pwd -P)
state="$CYBRA_HUB_STATE"
case "$state/" in "$root/"*) exit 2;; esac
[[ $(stat -c %u "$state") == "$(id -u)" && $(stat -c %a "$state") == 700 ]] || { echo 'Private mode-0700 Hub state required' >&2; exit 2; }
exec 5>"$state/autopatch.lock"
flock -n 5 || exit 75
rule="$state/autopatch-target"
work="$state/autopatch-worktrees"
mkdir -p "$work"
# Rule: nine lines (repository, branch, independently approved SHA) per three roles.
# The controller never sources the file, follows a moving unapproved head or touches an active checkout.
cycle() (
  set -euo pipefail
  [[ -f "$rule" && ! -L "$rule" ]] || { echo 'Autopatch rule not provisioned'; exit 3; }
  [[ $(stat -c %u "$rule") == "$(id -u)" && $(stat -c %a "$rule") == 600 ]] || exit 2
  mapfile -t lines < "$rule"
  [[ ${#lines[@]} == 9 ]] || exit 2
  [[ "${lines[1]}" == integration/board-hub-ledger-release-20261216 || "${lines[1]}" == integration/cybra-actions ]] || exit 2
  repos=(); refs=(); shas=(); paths=()
  for i in 0 3 6; do
    repo="${lines[i]}"; ref="${lines[i+1]}"; sha="${lines[i+2]}"
    [[ "$repo" == /* && "$sha" =~ ^[0-9a-f]{40}$ ]] || exit 2
    git check-ref-format "refs/heads/$ref" >/dev/null
    repo=$(cd "$repo" && pwd -P)
    [[ $(git -C "$repo" rev-parse --show-toplevel) == "$repo" ]] || exit 2
    case "$state/" in "$repo/"*) exit 2;; esac
    origin=$(git -C "$repo" remote get-url origin)
    if (( i == 0 )); then name=cybra-ads; else name=cybra-node; fi
    case "$origin" in
      "https://github.com/Lubnysash1980/$name"|"https://github.com/Lubnysash1980/$name.git"|"git@github.com:Lubnysash1980/$name.git") ;;
      *) echo 'Unexpected source repository' >&2; exit 2;;
    esac
    repos+=("$repo"); refs+=("$ref"); shas+=("$sha")
  done
  key="${shas[0]}-${shas[1]}-${shas[2]}"
  if [[ -f "$state/autopatch-applied" && ! -L "$state/autopatch-applied" ]] && [[ $(cat "$state/autopatch-applied") == "$key" ]]; then
    exit 0
  fi
  for j in 0 1 2; do
    repo="${repos[j]}"; ref="${refs[j]}"; sha="${shas[j]}"
    git -C "$repo" -c core.hooksPath=/dev/null fetch --no-tags origin "refs/heads/$ref"
    [[ $(git -C "$repo" rev-parse FETCH_HEAD) == "$sha" ]] || { echo "Unapproved branch head: role $j" >&2; exit 4; }
    dest="$work/$j-$sha"
    if [[ ! -e "$dest" && ! -L "$dest" ]]; then
      git -C "$repo" -c core.hooksPath=/dev/null worktree add --detach "$dest" "$sha"
    fi
    [[ -d "$dest" && ! -L "$dest" && $(git -C "$dest" rev-parse --show-toplevel) == "$dest" && $(git -C "$dest" rev-parse HEAD) == "$sha" && -z $(git -C "$dest" status --porcelain --untracked-files=normal) ]] || exit 2
    paths+=("$dest")
  done
  # Preserve the existing Golden target; do not restore or promote any dump.
  bash "$root/ops/cybra-pm2-patch.sh" "${paths[0]}" "${shas[0]}" "${paths[1]}" "${shas[1]}" "${paths[2]}" "${shas[2]}" 5>&-
  marker=$(mktemp "$state/.autopatch-applied.XXXXXXXX")
  printf '%s\n' "$key" > "$marker"
  mv -T -- "$marker" "$state/autopatch-applied"
  echo 'Autopatch applied; Hub QA results are separate.'
)
case "${1:---loop}" in
  --once) cycle;;
  --loop) while :; do
    # Run independently so a failure cannot break the PM2 controller loop.
    (cycle) & child=$!
    rc=0; wait "$child" || rc=$?
    if (( rc != 0 )); then printf 'Autopatch cycle blocked: %s\n' "$rc" >&2; fi
    sleep 600
  done;;
  *) exit 2;;
esac
