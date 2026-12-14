"""Independent verification of the Git base functions. Run: python git_base/verify_base.py"""
import tempfile
from pathlib import Path
from base import manifest_for, verify_manifest

def main():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        source = root / "sample.py"
        source.write_bytes(b"print('CYBRA')\n")
        baseline = manifest_for(root)
        assert verify_manifest(root, baseline), "initial verification failed"
        source.write_bytes(b"print('CHANGED')\n")
        assert not verify_manifest(root, baseline), "tampering was not detected"
        source.write_bytes(b"print('CYBRA')\n")
        assert verify_manifest(root, baseline), "restored content failed verification"
    print("PASS: initial, changed, restored")

if __name__ == "__main__":
    main()
