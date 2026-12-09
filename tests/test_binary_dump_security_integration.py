"""Security integration tests: malicious backup archives must never escape CYBRA.
Uses temporary directories only; expected to expose unsafe extraction until fixed.
"""
import importlib.util
import io
import os
from pathlib import Path
import tarfile
import tempfile
import unittest
from unittest.mock import patch

SOURCE = Path(__file__).resolve().parents[1] / "bin/cybra-binary-evolution.py"


class ArchiveIsolationIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.home = Path(self.temp.name) / "home"
        self.home.mkdir()
        self.root = self.home / "CYBRA"
        (self.root / "sandbox").mkdir(parents=True)
        (self.root / "bin").mkdir()
        (self.root / "bin" / "cybra_binmix").write_text("fixture", encoding="utf-8")
        with patch.dict(os.environ, {"HOME": str(self.home)}):
            spec = importlib.util.spec_from_file_location("cybra_binary_security", SOURCE)
            self.mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(self.mod)

    def _archive(self, name, member_name, link_target=None):
        path = self.root / "state" / "binary_backups" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        with tarfile.open(path, "w:gz") as archive:
            entry = tarfile.TarInfo(member_name)
            if link_target is None:
                payload = b"UNTRUSTED"
                entry.size = len(payload)
                archive.addfile(entry, io.BytesIO(payload))
            else:
                entry.type = tarfile.SYMTYPE
                entry.linkname = link_target
                archive.addfile(entry)
        return path

    def test_archive_with_parent_traversal_is_rejected(self):
        outside = self.home / "outside.txt"
        archive = self._archive("traversal.tar.gz", "../outside.txt")
        self.assertFalse(self.mod.rollback_binary(str(archive)), "Traversal archive must fail closed")
        self.assertFalse(outside.exists(), "Archive wrote outside CYBRA")

    def test_archive_with_absolute_member_is_rejected(self):
        outside = self.home / "absolute-outside.txt"
        archive = self._archive("absolute.tar.gz", str(outside))
        self.assertFalse(self.mod.rollback_binary(str(archive)), "Absolute member must fail closed")
        self.assertFalse(outside.exists(), "Archive wrote outside CYBRA")

    def test_archive_with_symlink_is_rejected(self):
        archive = self._archive("symlink.tar.gz", "sandbox/redirect", "../../outside.txt")
        self.assertFalse(self.mod.rollback_binary(str(archive)), "Symlink archive must fail closed")
        self.assertFalse((self.root / "sandbox" / "redirect").is_symlink())


if __name__ == "__main__":
    unittest.main()
