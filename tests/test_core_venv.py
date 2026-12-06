import importlib.util
import tempfile
import unittest
from pathlib import Path

spec = importlib.util.spec_from_file_location("core_check", Path(__file__).resolve().parents[1] / "ops/core-venv-check.py")
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)

class CoreCheck(unittest.TestCase):
    def test_missing_and_no_execution(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for path in mod.REQUIRED.values():
                target = root / path
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text("raise RuntimeError('must not execute')\n")
            result = mod.check(root)
            self.assertEqual(result["neuro"], "PENDING_MISSING")
            self.assertTrue(all(result[name] == "SYNTAX_OK" for name in mod.REQUIRED))
            target = root / mod.REQUIRED["executor"]
            target.write_text("def broken(\n")
            self.assertEqual(mod.check(root)["executor"], "COMPILE_FAILED")
            target.unlink()
            self.assertEqual(mod.check(root)["executor"], "MISSING")

if __name__ == "__main__":
    unittest.main()
