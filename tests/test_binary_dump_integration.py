"""Isolated end-to-end integration checks for binary backup/restore.
No live wallets, tokens, chain calls or production files are used.
"""
import hashlib
import importlib.util
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

CONTROLLER = Path(__file__).resolve().parents[1] / "bin/cybra-binary-evolution.py"


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


class BinaryDumpIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        home = Path(self.tmp.name)
        root = home / "CYBRA"
        (root / "sandbox").mkdir(parents=True)
        (root / "bin").mkdir()
        binary = root / "bin" / "cybra_binmix"
        binary.write_text("#!/bin/sh\necho running\n", encoding="utf-8")
        binary.chmod(0o755)
        self.payload = root / "sandbox" / "ledger_fixture.json"
        self.payload.write_bytes(b'{"ledger":"CYBRA","entries":[1,2,3]}')
        self.original = digest(self.payload)
        with patch.dict(os.environ, {"HOME": str(home)}):
            spec = importlib.util.spec_from_file_location("cybra_binary_integration", CONTROLLER)
            self.mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(self.mod)

    def test_backup_restore_sha256_round_trip(self):
        archive = self.mod.backup_binary()
        self.assertIsNotNone(archive, "Backup creation failed")
        self.assertTrue(Path(archive).is_file())
        self.payload.write_bytes(b"modified")
        self.assertTrue(self.mod.rollback_binary(archive))
        self.assertEqual(digest(self.payload), self.original, "Restored payload differs from original")

    def test_corrupt_archive_is_rejected(self):
        archive = self.mod.backup_binary()
        self.assertIsNotNone(archive)
        Path(archive).write_bytes(b"corrupt archive")
        self.assertFalse(self.mod.rollback_binary(archive))

    def test_missing_archive_is_not_success(self):
        self.assertFalse(self.mod.rollback_binary(str(Path(self.tmp.name) / "missing.tar.gz")))

    def test_failed_backup_does_not_claim_success(self):
        with patch.object(self.mod, "run", return_value=None):
            self.assertIsNone(self.mod.backup_binary())

    def test_unverified_fee_prevents_evolution(self):
        self.assertFalse(self.mod.check_token_fee())


if __name__ == "__main__":
    unittest.main()
