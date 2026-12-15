#!/usr/bin/env bash
# Pin two trusted local checkouts; save only allowlisted source, not runtime state.
set -euo pipefail
umask 077
[[ $# == 4 ]] || { echo 'Usage: sync HUB_DIR HUB_SHA LEDGER_DIR LEDGER_SHA' >&2; exit 2; }
hub=$(cd "$1" && pwd -P); hsha=$2
ledger=$(cd "$3" && pwd -P); lsha=$4
for sha in "$hsha" "$lsha"; do [[ $sha =~ ^[0-9a-f]{40}$ ]] || exit 2; done
[[ "$hub" != "$ledger" ]] || exit 2
validate() {
  [[ $(git -C "$1" rev-parse --show-toplevel) == "$1" && $(git -C "$1" rev-parse HEAD) == "$2" ]] &&
  [[ -z $(git -C "$1" status --porcelain --untracked-files=normal) ]]
}
validate "$hub" "$hsha"; validate "$ledger" "$lsha"
state=${CYBRA_HUB_STATE:-$HOME/.local/state/cybra-hub}
[[ $state == /* ]] || exit 2
mkdir -p "$state"; state=$(cd "$state" && pwd -P)
case "$state/" in "$hub/"*|"$ledger/"*) exit 2;; esac
exec 7>"$state/sync.lock"; flock -n 7 || exit 75
mkdir -p "$state/checkpoints"
stage=$(mktemp -d "$state/checkpoints/.stage.XXXXXXXX")
target=$(mktemp "$state/.ledger-target.XXXXXXXX")
trap 'rm -rf -- "$stage"; rm -f -- "$target"' EXIT
snapshot() {
  local repo=$1 sha=$2 name=$3 path
  shift 3
  for path; do
    mkdir -p "$stage/$name/$(dirname "$path")"
    git -C "$repo" show "$sha:$path" > "$stage/$name/$path"
  done
}
snapshot "$hub" "$hsha" hub scripts/cybra-hub-verify.sh scripts/cybra-hub-ledger-check.sh scripts/cybra-hub-loop.sh scripts/cybra-hub-cron.sh scripts/cybra-hub-nohup.sh ecosystem.hub.config.cjs
snapshot "$ledger" "$lsha" ledger qa/run-ledger-local.sh qa/run-ledger-loop.sh qa/run-ledger-cron.sh qa/ledger_v1_mapping.json modules/stakeawtodump/bin/dump.sh bin/cybra_dump_integrity.py ecosystem.ledger-qa.config.cjs
printf 'schema=1\nhub_commit=%s\nledger_commit=%s\nscope=allowlisted-source-only\nproduction_ready=false\ngolden_smart_dump=NOT_PROMOTED\n' "$hsha" "$lsha" > "$stage/manifest"
(cd "$stage" && find hub ledger -type f -print0 | sort -z | xargs -0 sha256sum > SHA256SUMS && sha256sum manifest >> SHA256SUMS && sha256sum -c SHA256SUMS)
validate "$hub" "$hsha"; validate "$ledger" "$lsha"
# Publish an immutable checkpoint directory, then update the next-cycle target atomically.
final="$state/checkpoints/checkpoint.${stage##*.}"
[[ ! -e $final && ! -L $final ]] || exit 2
mv -T -- "$stage" "$final"
printf '%s\n%s\n' "$ledger" "$lsha" > "$target"
mv -T -- "$target" "$state/ledger-target"
printf 'Checkpoint: %s\nLedger target: %s\n' "$final" "$lsha"
