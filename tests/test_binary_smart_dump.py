"""Regression tests for CYBRA binary backup and restore safety.

Run: python3 -m unittest discover -s tests -p 'test_binary_smart_dump.py'
These tests intentionally fail until the binary controller is repaired.
"""
import ast
import pathlib
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
SOURCE = ROOT / "bin" / "cybra-binary-evolution.py"


class BinarySmartDumpSafetyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = SOURCE.read_text(encoding="utf-8")

    def test_controller_has_valid_python_syntax(self):
        ast.parse(self.source, filename=str(SOURCE))

    def test_token_fee_does_not_grant_unverified_permission(self):
        tree = ast.parse(self.source)
        fn = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "check_token_fee")
        self.assertFalse(
            any(isinstance(n, ast.Return) and isinstance(n.value, ast.Constant)
                and n.value.value is True for n in ast.walk(fn)),
            "Token fee must not return unconditional True",
        )

    def test_backup_checks_subprocess_success(self):
        tree = ast.parse(self.source)
        fn = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "backup_binary")
        calls = [n for n in ast.walk(fn) if isinstance(n, ast.Call)]
        self.assertTrue(
            any(any(k.arg == "check" and isinstance(k.value, ast.Constant) and k.value.value is True
                    for k in c.keywords) for c in calls)
            or any(isinstance(n, ast.Attribute) and n.attr in ("check_returncode", "returncode")
                   for n in ast.walk(fn)),
            "Backup must verify archive command success before reporting success",
        )

    def test_restore_uses_checked_tar_extraction(self):
        tree = ast.parse(self.source)
        fn = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "rollback_binary")
        calls = [n for n in ast.walk(fn) if isinstance(n, ast.Call)]
        self.assertTrue(
            any(isinstance(c.func, ast.Attribute) and c.func.attr == "extractall"
                and any(k.arg == "filter" and isinstance(k.value, ast.Constant)
                        and k.value.value == "data" for k in c.keywords)
                for c in calls),
            "Restore must use filtered tar extraction",
        )
        self.assertTrue(
            any(isinstance(n, ast.Try) and n.handlers for n in ast.walk(fn)),
            "Restore must handle archive extraction errors",
        )


if __name__ == "__main__":
    unittest.main()
