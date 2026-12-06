"""Compile core entry points without imports, subprocesses or state changes."""
import json
import sys
from pathlib import Path

REQUIRED = {
    "parliament": "modules/module_121_parlament/parliament.py",
    "executor": "modules/module_121_parlament/executor.py",
    "planner": "modules/module_121_parlament/todo.py",
    "orchestrator": "modules/module_121_parlament/orchestrator.py",
}
OPTIONAL = {"neuro": "modules/module_500_neuro/neuro.py"}

def check(root):
    root = Path(root).resolve()
    results = {}
    for name, relative in {**REQUIRED, **OPTIONAL}.items():
        path = root / relative
        if not path.is_file():
            results[name] = "MISSING" if name in REQUIRED else "PENDING_MISSING"
        elif not path.resolve().is_relative_to(root):
            results[name] = "UNSAFE_PATH"
        else:
            try:
                compile(path.read_bytes(), relative, "exec", dont_inherit=True)
            except (OSError, SyntaxError, ValueError):
                results[name] = "COMPILE_FAILED"
            else:
                results[name] = "SYNTAX_OK"
    return results

def main():
    results = check(sys.argv[1])
    print(json.dumps({"scope": "syntax_only", "modules": results}, indent=2))
    return int(any(v not in ("SYNTAX_OK", "PENDING_MISSING") for v in results.values()))

if __name__ == "__main__":
    raise SystemExit(main())
