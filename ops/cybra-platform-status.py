#!/usr/bin/env python3
"""Read-only CYBRA local Actions status; no financial or deployment operations."""
import argparse
import hashlib
import json
import re
import time
from pathlib import Path

SHA = re.compile(r"[0-9a-f]{40}")
BASE = {"actions.manifest", "actions.SHA256SUMS", "targets.json", "watchdog.sh", "sync.sh", "ecosystem.hub.config.cjs"}
PATCH = {"hub-stage.sh", "hub-activate.sh"}


def read(p):
    if p.is_symlink() or not p.is_file():
        raise ValueError("unsafe evidence")
    return p.read_bytes()


def digest(b):
    return hashlib.sha256(b).hexdigest()


def manifest(b):
    pairs = [s.split("=", 1) for s in b.decode().splitlines()]
    m = dict(pairs)
    if len(m) != len(pairs):
        raise ValueError("duplicate field")
    return m


def target(state, name):
    t = read(state / name).decode().splitlines()
    if len(t) != 2 or not Path(t[0]).is_absolute() or not SHA.fullmatch(t[1]):
        raise ValueError("invalid target")
    return t


def latest(root, pattern):
    if root.is_symlink():
        raise ValueError("unsafe root")
    dirs = [p for p in root.glob(pattern) if (p / "SHA256SUMS").exists()]
    return max(dirs, key=lambda p: p.lstat().st_mtime_ns, default=None)


def verified(p, names):
    if p.is_symlink() or not p.is_dir():
        raise ValueError("unsafe directory")
    data = {n: read(p / n) for n in names}
    sums = "".join(digest(data[n]) + "  " + n + "\n" for n in names).encode()
    if read(p / "SHA256SUMS") != sums:
        raise ValueError("checksum mismatch")
    return data, sums


def status(state):
    r = {"schema": 1, "scope": "local Actions evidence only", "status": "NOT_AVAILABLE",
         "hub": "UNKNOWN", "ledger": "UNKNOWN", "board": "UNKNOWN", "autostake": "UNKNOWN",
         "production_ready": False, "board_published": False, "golden_smart_dump": "NOT_PROMOTED"}
    try:
        if state.is_symlink():
            raise ValueError("unsafe state")
        pending = state / "hub-activation.pending"
        if pending.exists() or pending.is_symlink():
            return dict(r, status="ACTIVATION_PENDING")
        hub, ledger = target(state, "board-target"), target(state, "ledger-target")
        r.update(hub_commit=hub[1], ledger_commit=ledger[1])
        run = latest(state, "run.*")
        if run is None:
            return r
        data, sums = verified(run, ["test.log", "ledger.log", "board.log", "manifest"])
        m = manifest(data["manifest"])
        if m.get("commit") != hub[1] or m.get("ledger_commit") != ledger[1]:
            return dict(r, status="STALE_REVISION")
        if any(m.get(k) != v for k, v in {"production_ready":"false", "board_published":"false", "golden_smart_dump":"NOT_PROMOTED"}.items()):
            raise ValueError("unexpected scope")
        r.update(hub="LOCAL_PASS" if m.get("hub_exit") == "0" else "NOT_PASS",
                 ledger="OFFLINE_PASS" if m.get("ledger_exit") == "0" and m.get("ledger_status") == "OFFLINE_PASS" else "NOT_PASS",
                 board="LOCAL_GATE_PASS" if m.get("board_exit") == "0" and m.get("board_status") == "LOCAL_GATE_PASS" else "NOT_PASS",
                 completed_epoch=int((run / "SHA256SUMS").stat().st_mtime))
        all_pass = (r["hub"], r["ledger"], r["board"]) == ("LOCAL_PASS", "OFFLINE_PASS", "LOCAL_GATE_PASS") and m.get("exit_code") == "0"
        p = latest(state / "autostake", "stake.*")
        if p is not None:
            if p.is_symlink() or not p.is_dir():
                raise ValueError("unsafe checkpoint")
            names = {f.name for f in p.iterdir()} - {"SHA256SUMS"}
            if names not in (BASE, BASE | PATCH):
                raise ValueError("unexpected checkpoint layout")
            snap, ss = verified(p, sorted(names))
            if p.name != "stake." + digest(ss):
                raise ValueError("checkpoint name mismatch")
            t = json.loads(snap["targets.json"])
            if not isinstance(t, dict):
                raise ValueError("invalid checkpoint targets")
            r["autostake"] = "CHECKPOINT_PASS" if t.get("hub") == hub and t.get("ledger") == ledger and t.get("source_only") is True and t.get("production_ready") is False and snap["actions.manifest"] == data["manifest"] and snap["actions.SHA256SUMS"] == sums else "STALE_CHECKPOINT"
        if pending.exists() or pending.is_symlink() or target(state, "board-target") != hub or target(state, "ledger-target") != ledger:
            return dict(r, status="STATE_CHANGED", hub="UNKNOWN", ledger="UNKNOWN", board="UNKNOWN", autostake="UNKNOWN")
        r["status"] = "LOCAL_PASS" if all_pass and r["autostake"] == "CHECKPOINT_PASS" else "INCOMPLETE"
        if time.time() - r["completed_epoch"] > 1800:
            r["status"] = "STALE_RUN"
        return r
    except (OSError, ValueError, TypeError, KeyError):
        return dict(r, status="INVALID_EVIDENCE", hub="UNKNOWN", ledger="UNKNOWN", board="UNKNOWN", autostake="UNKNOWN")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state", type=Path, default=Path.home() / ".local/state/cybra-hub")
    args = parser.parse_args()
    result = status(args.state)
    print(json.dumps(result, sort_keys=True))
    raise SystemExit(0 if result["status"] == "LOCAL_PASS" else 2)
