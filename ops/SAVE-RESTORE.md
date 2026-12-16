# CYBRA Save / Restore

Independent backup branch. Do not merge or deploy as part of Board releases.

## Save
Run `python3 ops/cybra-git-backup.py` on Android to save local Git refs and HEAD to ~/cybra-git-backups. Use `--usb /storage/XXXX-XXXX` with the actual writable USB mount, or `--copy SNAPSHOT --usb USB_PATH` to copy a verified snapshot later without rebuilding. Use `--complete` only when sufficient space and authenticated network access are available. It fetches origin branches/tags into the backup without changing the source repository.

## Verify
Run `python3 ops/cybra-git-backup.py --verify SNAPSHOT`. Inspect manifest.json for shallow history and dirty worktrees. SHA-256 detects accidental corruption; it does not authenticate untrusted media.

## Restore
Restore only trusted snapshots. Verify first, inspect manifest.json and archive member names, concatenate the listed parts for one repository in manifest order into a tar.gz, then extract into an empty private directory on the device. Never extract over active CYBRA or PM2 state. Run git fsck --full on the extracted bare repository and check HEAD and refs against the manifest. Clone from that local repository or inspect its history offline. Preserve the original archive. Restore automation is a separate gate; no automatic PM2 restart, production deployment or financial-state restoration.

## Scope and safeguards
Only committed objects reachable from refs and HEAD (including stash); not reflogs, working changes, ignored files, Git configuration, LFS payloads outside Git objects, or live runtime state. Shallow history remains shallow unless --complete succeeds. Committed secrets may be present: keep both copies private; encryption is not provided by this script. Physical USB/Android tests remain pending. Android may restrict direct access to USB mounts.

## Mapping
ACT-020: backup and integrity.
ACT-021: isolated restore utility and negative tests (planned).
ACT-022: optional AutoStake/Cron integration after device verification (planned).
