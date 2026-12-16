#!/usr/bin/env python3
"""CYBRA AutoStake: local verified Actions recovery checkpoint, no live wallets or secrets."""
import hashlib
import json
import os
import re
import shutil
import stat
import tempfile
from pathlib import Path
import fcntl

os.umask(0o077)
home = Path.home()
state = Path(os.environ.get("CYBRA_HUB_STATE", home / ".local/state/cybra-hub"))
control = home / ".local/cybra-actions-control"
out = state / "autostake"
out.mkdir(mode=0o700, parents=True, exist_ok=True)

def read(p):
    if p.is_symlink() or not p.is_file():
        raise ValueError("unsafe or missing file: " + str(p))
    return p.read_bytes()

def digest(data):
    return hashlib.sha256(data).hexdigest()

def target(name):
    lines = read(state / name).decode().splitlines()
    if len(lines) != 2 or not Path(lines[0]).is_absolute() or not re.fullmatch(r"[0-9a-f]{40}", lines[1]):
        raise ValueError("invalid " + name)
    return lines

OLD_RUN_FILES = ('test.log', 'ledger.log', 'board.log', 'manifest')
NEW_RUN_FILES = ('test.log', 'ledger.log', 'board.log', 'bridge.log', 'bridge-audit.log', 'golden.log', 'manifest')


def run_files(run, state):
    raw = read(run / 'SHA256SUMS')
    names = tuple(line.split('  ', 1)[1] for line in raw.decode().splitlines() if '  ' in line)
    if names not in (OLD_RUN_FILES, NEW_RUN_FILES):
        raise ValueError('unexpected evidence layout')
    files = {n: read(run / n) for n in names}
    expected = ''.join(digest(files[n]) + '  ' + n + '\n' for n in names).encode()
    if raw != expected:
        raise ValueError('checksum mismatch')
    pairs = [s.split('=', 1) for s in files['manifest'].decode().splitlines()]
    m = dict(pairs)
    if len(m) != len(pairs):
        raise ValueError('duplicate field')
    bridge_target = state / 'bridge-target'
    golden_target = state / 'golden-target'
    if names == OLD_RUN_FILES:
        if any(k.startswith(('bridge_', 'golden_status', 'golden_exit')) for k in m) or any(p.exists() or p.is_symlink() for p in (bridge_target, golden_target)):
            raise ValueError('legacy evidence cannot certify new lanes')
        return files, expected, m, True
    if not bridge_target.exists() and not bridge_target.is_symlink():
        bridge_ok = False
    else:
        lines = read(bridge_target).decode().splitlines()
        if len(lines) != 2 or not Path(lines[0]).is_absolute() or not re.fullmatch(r'[0-9a-f]{40}', lines[1]):
            raise ValueError('invalid bridge target')
        bridge_ok = m.get('bridge_commit') == lines[1] and m.get('bridge_status') == 'FIXTURE_PASS' and m.get('bridge_exit') == '0'
    golden_ok = (m.get('golden_status'), m.get('golden_exit')) == ('VERIFIED_FILE_INTEGRITY', '0') if golden_target.exists() or golden_target.is_symlink() else (m.get('golden_status'), m.get('golden_exit')) == ('NOT_CONFIGURED', '3')
    return files, expected, m, bridge_ok and golden_ok


def main():
    with (state / "watchdog.lock").open("a") as watchdog, (state / "verification.lock").open("a") as gate, (out / "lock").open("a") as lock:
        try:
            fcntl.flock(watchdog, fcntl.LOCK_EX | fcntl.LOCK_NB)
            fcntl.flock(gate, fcntl.LOCK_EX | fcntl.LOCK_NB)
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print("AutoStake: busy; defer")
            return
        if os.path.lexists(state / "hub-activation.pending"):
            print("AutoStake: interrupted activation; defer")
            return
        hub, hsha = target("board-target")
        ledger, lsha = target("ledger-target")
        candidates = sorted((p for p in state.glob("run.*") if p.is_dir() and not p.is_symlink() and (p / "SHA256SUMS").is_file()), key=lambda p: p.stat().st_mtime_ns, reverse=True)
        if not candidates:
            print("AutoStake: no completed run")
            return
        run = candidates[0]
        files, expected, m, lanes_ok = run_files(run, state)
        if not lanes_ok or not all(m.get(k) == v for k, v in {"commit":hsha, "ledger_commit":lsha, "exit_code":"0", "hub_exit":"0", "ledger_exit":"0", "board_exit":"0", "ledger_status":"OFFLINE_PASS", "board_status":"LOCAL_GATE_PASS"}.items()):
            print("AutoStake: current revisions not fully verified")
            return
        payload = {
            "actions.manifest": files["manifest"],
            "actions.SHA256SUMS": expected,
            "targets.json": (json.dumps({"hub":[hub,hsha],"ledger":[ledger,lsha],"pm2_name":"cybra-hub-verify","node_major":24,"cycle_seconds":600,"watchdog_minutes":2,"source_only":True,"production_ready":False,"golden_smart_dump":"NOT_PROMOTED"},sort_keys=True)+"\n").encode(),
            "watchdog.sh": read(control / "ops/cybra-actions-watchdog.sh"),
            "sync.sh": read(control / "ops/cybra-actions-sync.sh"),
            "ecosystem.hub.config.cjs": read(Path(hub) / "ecosystem.hub.config.cjs"),
        }
        # Preserve both Hub patch entrypoints together, never the secret-bearing ENV wrapper.
        patch_files = {"hub-stage.sh": control / "ops/cybra-hub-stage.sh",
                       "hub-activate.sh": control / "ops/cybra-hub-activate.sh"}
        if any(os.path.lexists(p) for p in patch_files.values()):
            payload.update({name: read(p) for name, p in patch_files.items()})
        sums = "".join(digest(v)+"  "+n+"\n" for n,v in sorted(payload.items())).encode()
        final = out / ("stake." + digest(sums))
        if final.exists():
            if final.is_symlink() or read(final / "SHA256SUMS") != sums or any(read(final / n) != v for n,v in payload.items()):
                raise ValueError("existing AutoStake checkpoint corrupted")
            print("AutoStake: verified checkpoint already exists")
            return
        stage = Path(tempfile.mkdtemp(prefix=".stage.", dir=out))
        try:
            for n,v in payload.items():
                (stage / n).write_bytes(v)
            (stage / "SHA256SUMS").write_bytes(sums)
            if any(digest(read(stage / n)) != digest(v) for n,v in payload.items()):
                raise ValueError("checkpoint verification failed")
            stage.rename(final)
        finally:
            if stage.exists():
                shutil.rmtree(stage)
        print("AutoStake: verified checkpoint " + str(final))
        # Preserve damaged evidence. Keep the newest 50 intact snapshots.
        valid=[]
        for p in out.glob("stake.*"):
            try:
                if p.is_symlink() or not p.is_dir(): continue
                sums0=read(p/"SHA256SUMS")
                if p.name != "stake."+digest(sums0): continue
                if all(read(p/n) and digest(read(p/n))==h for h,n in (line.split("  ",1) for line in sums0.decode().splitlines()) if n in payload) and set(x.name for x in p.iterdir())==set(payload)|{"SHA256SUMS"}:
                    if sums0 == "".join(digest(read(p/n))+"  "+n+"\n" for n in sorted(payload)).encode(): valid.append(p)
            except (OSError,ValueError,UnicodeError): continue
        for p in sorted(valid,key=lambda x:x.stat().st_mtime_ns,reverse=True)[50:]:
            shutil.rmtree(p)

if __name__ == "__main__":
    main()
