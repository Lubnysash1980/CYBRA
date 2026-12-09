"""Cross-module integration contract for Ledger and Binary Smart Dump.

Fails if either module or its safety regression coverage is missing.
"""
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]

class LedgerBinaryIntegrationTests(unittest.TestCase):
    def test_both_modules_present(self):
        for path in ("ledger/index.html", "ledger/transfer-validation.js", "bin/cybra-binary-evolution.py"):
            with self.subTest(path=path):
                self.assertTrue((ROOT / path).is_file(), path)

    def test_binary_regression_suite_present(self):
        for path in ("tests/test_binary_smart_dump.py", "tests/test_binary_dump_integration.py", "tests/test_binary_dump_security_integration.py"):
            with self.subTest(path=path):
                self.assertTrue((ROOT / path).is_file(), path)

    def test_ledger_does_not_depend_on_binary_restore_for_transactions(self):
        source = (ROOT / "ledger/transfer-validation.js").read_text(encoding="utf-8")
        self.assertIn("prepareTransfer", source)
        self.assertNotIn("rollback_binary", source)
        self.assertNotIn("backup_binary", source)

if __name__ == "__main__":
    unittest.main()
