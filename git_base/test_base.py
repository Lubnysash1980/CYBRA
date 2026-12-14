import tempfile
import unittest
from pathlib import Path
from base import manifest_for, verify_manifest, encode_manifest

class BaseTests(unittest.TestCase):
    def test_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "module.py").write_text("VALUE = 1\n", encoding="utf-8")
            manifest = manifest_for(tmp)
            self.assertTrue(verify_manifest(tmp, manifest))
            self.assertIn("module.py", manifest["files"])
            self.assertIn("cybra-git-base-v1", encode_manifest(manifest))

    def test_modified_file_detected(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp, "module.py")
            p.write_text("a", encoding="utf-8")
            manifest = manifest_for(tmp)
            p.write_text("b", encoding="utf-8")
            self.assertFalse(verify_manifest(tmp, manifest))

    def test_added_file_detected(self):
        with tempfile.TemporaryDirectory() as tmp:
            manifest = manifest_for(tmp)
            Path(tmp, "new.txt").write_text("new", encoding="utf-8")
            self.assertFalse(verify_manifest(tmp, manifest))

if __name__ == "__main__":
    unittest.main()
