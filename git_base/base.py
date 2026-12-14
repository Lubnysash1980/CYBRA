"""Small, dependency-free CYBRA Git base functions. No financial or storage side effects."""
import hashlib
import json
from pathlib import Path

def manifest_for(root):
    root = Path(root).resolve()
    if not root.is_dir():
        raise ValueError("root must be a directory")
    entries = {}
    for path in sorted(root.rglob("*")):
        if path.is_symlink():
            raise ValueError("symlinks are not allowed")
        if path.is_file():
            relative = path.relative_to(root).as_posix()
            entries[relative] = hashlib.sha256(path.read_bytes()).hexdigest()
    return {"schema": "cybra-git-base-v1", "files": entries}

def verify_manifest(root, manifest):
    if manifest.get("schema") != "cybra-git-base-v1" or not isinstance(manifest.get("files"), dict):
        return False
    return manifest_for(root) == manifest

def encode_manifest(manifest):
    return json.dumps(manifest, sort_keys=True, ensure_ascii=False, indent=2) + "\n"
