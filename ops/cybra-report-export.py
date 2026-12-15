#!/usr/bin/env python3
"""Publish a private, atomic CYBRA Actions JSON snapshot; never deploy or execute patches."""
import argparse
import fcntl
import importlib.util
import json
import os
from pathlib import Path
import re
import tempfile


FIELDS = {"schema", "scope", "status", "hub", "ledger", "board", "autostake",
          "production_ready", "board_published", "golden_smart_dump",
          "hub_commit", "ledger_commit", "completed_epoch"}
STATES = {"LOCAL_PASS", "INCOMPLETE", "NOT_AVAILABLE", "INVALID_EVIDENCE",
          "STALE_REVISION", "STALE_RUN", "ACTIVATION_PENDING", "STATE_CHANGED"}


def export(state, reader):
    os.umask(0o077)
    if state.is_symlink() or not state.is_dir():
        raise ValueError("invalid state directory")
    with (state / "watchdog.lock").open("a") as watchdog, (state / "verification.lock").open("a") as verify:
        try:
            for lock in (watchdog, verify):
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return 75
        report = reader(state)
        if (not isinstance(report, dict) or set(report) - FIELDS or
                report.get("schema") != 1 or report.get("scope") != "local Actions evidence only" or
                report.get("status") not in STATES or report.get("production_ready") is not False or
                report.get("board_published") is not False or report.get("golden_smart_dump") != "NOT_PROMOTED"):
            raise ValueError("unsafe report")
        for key, allowed in {"hub": {"LOCAL_PASS", "NOT_PASS", "UNKNOWN"},
                             "ledger": {"OFFLINE_PASS", "NOT_PASS", "UNKNOWN"},
                             "board": {"LOCAL_GATE_PASS", "NOT_PASS", "UNKNOWN"},
                             "autostake": {"CHECKPOINT_PASS", "STALE_CHECKPOINT", "UNKNOWN"}}.items():
            if report.get(key) not in allowed:
                raise ValueError("invalid lane")
        for key in ("hub_commit", "ledger_commit"):
            if key in report and not re.fullmatch(r"[0-9a-f]{40}", report[key]):
                raise ValueError("invalid SHA")
        if "completed_epoch" in report and (type(report["completed_epoch"]) is not int or report["completed_epoch"] <= 0):
            raise ValueError("invalid timestamp")
        out = state / "reports"
        if out.is_symlink():
            raise ValueError("unsafe report directory")
        out.mkdir(mode=0o700, exist_ok=True)
        if out.stat().st_uid != os.getuid() or out.stat().st_mode & 0o077:
            raise ValueError("report directory must be private")
        final = out / "cybra-actions.json"
        if final.is_symlink() or (final.exists() and not final.is_file()):
            raise ValueError("unsafe report destination")
        fd, name = tempfile.mkstemp(prefix=".report.", dir=out)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(report, f, sort_keys=True)
                f.write("\n")
                f.flush()
                os.fsync(f.fileno())
            os.replace(name, final)
        finally:
            Path(name).unlink(missing_ok=True)
        return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state", type=Path, default=Path.home() / ".local/state/cybra-hub")
    args = parser.parse_args()
    spec = importlib.util.spec_from_file_location("platform_status", Path(__file__).with_name("cybra-platform-status.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    try:
        rc = export(args.state, module.status)
        print("CYBRA report: " + ("busy; defer" if rc == 75 else "snapshot exported"))
    except (OSError, ValueError, TypeError) as exc:
        print("CYBRA report: blocked (" + type(exc).__name__ + ")")
        rc = 2
    raise SystemExit(rc)
