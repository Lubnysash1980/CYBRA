"""Read-only component freshness diagnostics; never runs component code."""
import json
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


def last_change(root, component):
    if component not in COMPONENTS:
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
    priority, interval = COMPONENTS[component]
    code_age = age_days(changed, now)
    check_age = age_days(checked, now)
    # A fresh code change does not substitute for a successful functional test.
    current = (code_age is not None and check_age is not None
               and checked >= changed and now - checked < interval * DAY)
    return {"component_id": component, "base_priority": priority,
            "code_age_days": code_age, "check_age_days": check_age,
            "code_stale": None if code_age is None else code_age >= 30,
            "status": "current" if current else "review_due"}


def collect(root=ROOT, now=None, verified=None):
    # verified is optional, supplied only by a trusted functional-test caller.
    now = int(time.time()) if now is None else now
    verified = verified or {}
    return [assess(name, last_change(root, name), verified.get(name), now)
            for name in COMPONENTS]


def issues(root=ROOT):
    # Until runtime evidence is wired, unknown checks are diagnostic-only.
    return [{"id": "freshness." + r["component_id"],
             "name": "Freshness: " + r["component_id"],
             "status": "warn", "detail": json.dumps(r, ensure_ascii=False),
             "fix_hint": "Verify component functionality; do not change code solely for age."}
            for r in collect(root) if r["status"] == "review_due"]


if __name__ == "__main__":
    print(json.dumps(collect(), indent=2, ensure_ascii=False))
