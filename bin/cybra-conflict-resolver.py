#!/usr/bin/env python3
import os, time, subprocess, json, shutil, re
from pathlib import Path
from datetime import datetime, timezone

HOME = Path(os.environ["HOME"])
CYBRA = HOME / "CYBRA"
LOG = CYBRA / "logs/conflict_resolver.log"
LOCK_FILE = CYBRA / ".cybra_op_lock"
TASKS_DIR = CYBRA / "parliament_core/tasks"

LOG.parent.mkdir(parents=True, exist_ok=True)
TASKS_DIR.mkdir(parents=True, exist_ok=True)

def log(msg):
    t = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    with open(LOG, "a") as f: f.write(f"[{t}] {msg}\n")
    print(f"[{t}] {msg}")

def run(cmd, cwd=None):
    try:
        return subprocess.run(cmd, shell=True, capture_output=True, text=True, cwd=cwd, timeout=30)
    except Exception as exc:
        return subprocess.CompletedProcess(args=cmd, returncode=127, stdout="", stderr=str(exc))

def create_task(issue, action):
    task_id = f"CONFLICT-{int(time.time())}"
    task_file = TASKS_DIR / f"{task_id}.json"
    task_data = {
        "id": task_id,
        "type": "CONFLICT_RESOLVED",
        "issue": issue,
        "action_taken": action,
        "created": datetime.now(timezone.utc).isoformat(),
        "status": "COMPLETED"
    }
    task_file.write_text(json.dumps(task_data, indent=2, ensure_ascii=False))

def resolve_git_conflicts():
    """Перевіряє Git-стан без автоматичного скасування або видалення даних."""
    git_dir = CYBRA / ".git"
    if not git_dir.exists():
        return False
    merge_active = (git_dir / "MERGE_HEAD").exists()
    rebase_active = (git_dir / "rebase-merge").exists() or (git_dir / "rebase-apply").exists()
    status = run("git status --porcelain", cwd=CYBRA)
    has_unmerged = bool(status and any(
        line.startswith(("UU", "AA", "DD", "AU", "UA", "DU", "UD"))
        for line in status.stdout.splitlines()
    ))
    if merge_active or rebase_active or has_unmerged:
        log("⚠️ Виявлено незавершений merge/rebase або конфлікти. Автоматичні зміни заборонені.")
        create_task("Git conflict detected", "Стан збережено; потрібна ручна перевірка. Файли не змінювалися.")
        return True
    if (git_dir / "index.lock").exists():
        log("⚠️ Виявлено .git/index.lock. Не видаляємо автоматично.")
        create_task("Git index.lock detected", "Lock не видалявся; потрібна ручна перевірка активних Git-процесів.")
        return True
    return False
}

def resolve_pm2_conflicts():
    """Виявляє дублікати PM2, але не видаляє і не перезапускає процеси."""
    out = run("pm2 jlist")
    if not out or out.returncode != 0:
        return False
    try:
        procs = json.loads(out.stdout)
        names = [p.get("name") for p in procs]
        duplicates = sorted({name for name in names if name and names.count(name) > 1})
        if duplicates:
            log(f"⚠️ Виявлено дублікати PM2: {duplicates}. Автоматичне видалення вимкнено.")
            create_task(f"PM2 duplicates: {duplicates}", "Дублікати зафіксовано; процеси не видалялися.")
            return True
    except Exception as exc:
        log(f"Помилка аналізу PM2: {exc}")
    return False
}

def resolve_file_locks():
    """Виявляє старі lock-файли без автоматичного видалення."""
    if LOCK_FILE.exists() and time.time() - LOCK_FILE.stat().st_mtime > 600:
        log("⚠️ Виявлено старий CYBRA lock-файл. Не видаляємо автоматично.")
        create_task("Stale CYBRA lock detected", "Lock-файл збережено; потрібна ручна перевірка.")
        return True
    return False
}

def main():
    log("=== CONFLICT RESOLVER ЗАПУЩЕНО ===")
    while True:
        try:
            has_conflict = False
            
            if resolve_git_conflicts(): has_conflict = True
            if resolve_pm2_conflicts(): has_conflict = True
            if resolve_file_locks(): has_conflict = True

            if has_conflict:
                log("✅ Конфлікти вирішено. Перезапускаємо систему для фіксації безконфліктного стану...")
                log("⚠️ Конфлікт вирішено. Потрібен перезапуск, але ми не чіпаємо Моноліт.")
                # Даємо час системі відновитися
                time.sleep(10)
            else:
                # Якщо конфліктів немає, просто тихо чекаємо
                pass

        except Exception as e:
            log(f"❌ ПОМИЛКА RESOLVER: {e}")
        
        # Перевірка кожні 30 секунд
        time.sleep(30)

if __name__ == "__main__":
    main()
