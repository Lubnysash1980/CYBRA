"""Read-only component freshness diagnostics; never runs component code."""
import json
import re
import subprocess
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
# Base importance, not a grant of execution privileges.
COMPONENTS = {
    "module_405_task_engine": (0, 7),
    "module_121_parlament": (1, 7),
    "module_330_selfheal": (1, 7),
    "module_398_webui": (2, 7),
    "module_128_dashboard": (2, 7),
    "module_402_menu_doctor": (2, 7),
    "module_408_menu_tester": (2, 7),
    "module_137_escrow": (1, 7),
}
DAY = 86400
MODULE_NAME = re.compile(r'module_[0-9]+_[A-Za-z0-9_]+\Z', re.ASCII)


def discover(root):
    """Enumerate tracked module directories at HEAD, not untrusted working files."""
    try:
        result = subprocess.run(
            ['git', '-C', str(root), 'ls-tree', '-d', '--name-only', '-z', 'HEAD:modules'],
            capture_output=True, text=True, timeout=10, check=True)
        return sorted({name for name in result.stdout.split('\x00') if MODULE_NAME.fullmatch(name)})
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def complete_history(root):
    try:
        result = subprocess.run(['git', '-C', str(root), 'rev-parse', '--is-shallow-repository'],
                                capture_output=True, text=True, timeout=5, check=True)
        return result.stdout.strip() == 'false'
    except (OSError, subprocess.SubprocessError):
        return False


def last_change(root, component):
    if not isinstance(component, str) or not MODULE_NAME.fullmatch(component):
        raise ValueError("unknown component")
    try:
        result = subprocess.run(
            ["git", "-C", str(root), "log", "-1", "--format=%ct", "HEAD",
             "--", "modules/" + component],
            capture_output=True, text=True, timeout=5, check=True)
        return int(result.stdout.strip()) if result.stdout.strip() else None
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def age_days(timestamp, now):
    if type(timestamp) is not int or timestamp < 0 or timestamp > now:
        return None
    return int((now - timestamp) // DAY)


def assess(component, changed, checked, now):
    priority, interval = COMPONENTS.get(component, (3, 7))
    code_age = age_days(changed, now)
    check_age = age_days(checked, now)
    # A fresh code change does not substitute for a successful functional test.
    current = (code_age is not None and check_age is not None
               and checked >= changed and now - checked < interval * DAY)
    return {"component_id": component, "base_priority": priority,
            "priority_classified": component in COMPONENTS,
            "code_age_days": code_age, "check_age_days": check_age,
            "code_stale": None if code_age is None else code_age >= 30,
            "status": "current" if current else "review_due"}


def collect(root=ROOT, now=None, verified=None):
    # verified is optional, supplied only by a trusted functional-test caller.
    now = int(time.time()) if now is None else now
    verified = verified or {}
    inventory = discover(root)
    full = complete_history(root)
    names = sorted(COMPONENTS) if inventory is None else inventory
    rows = []
    for name in names:
        row = assess(name, last_change(root, name) if full else None,
                     verified.get(name), now)
        row["inventory_complete"] = inventory is not None
        row["history_complete"] = full
        rows.append(row)
    return sorted(rows, key=lambda r: (r["base_priority"],
        r["code_age_days"] is None, -(r["code_age_days"] or 0), r["component_id"]))


def issues(root=ROOT):
    # Until runtime evidence is wired, unknown checks are diagnostic-only.
    rows = collect(root)
    result = [{"id": "freshness." + r["component_id"],
             "name": "Freshness: " + r["component_id"],
             "status": "warn", "detail": json.dumps(r, ensure_ascii=False),
             "fix_hint": "Verify component functionality; do not change code solely for age."}
            for r in rows if r["status"] == "review_due"]
    if not rows or not all(r["inventory_complete"] for r in rows):
        result.append({"id": "freshness.inventory", "name": "Freshness: inventory",
                       "status": "warn", "detail": "Tracked inventory unavailable or empty",
                       "fix_hint": "Verify repository inventory."})
    return result


if __name__ == "__main__":
    print(json.dumps(collect(), indent=2, ensure_ascii=False))
