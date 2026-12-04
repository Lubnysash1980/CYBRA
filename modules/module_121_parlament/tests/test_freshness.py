import sys
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import freshness as f


class FreshnessTests(unittest.TestCase):
    NOW = 100 * f.DAY
    NAME = "module_405_task_engine"

    def test_unknown_is_not_zero_or_current(self):
        r = f.assess(self.NAME, None, None, self.NOW)
        self.assertIsNone(r["code_age_days"])
        self.assertIsNone(r["code_stale"])
        self.assertEqual(r["status"], "review_due")

    def test_old_stable_code_can_be_current(self):
        r = f.assess(self.NAME, 1, self.NOW - f.DAY, self.NOW)
        self.assertTrue(r["code_stale"])
        self.assertEqual(r["status"], "current")

    def test_recent_commit_does_not_prove_runtime(self):
        self.assertEqual(f.assess(self.NAME, self.NOW, None, self.NOW)["status"],
                         "review_due")

    def test_check_before_change_is_stale(self):
        self.assertEqual(f.assess(self.NAME, self.NOW, self.NOW-1, self.NOW)["status"],
                         "review_due")

    def test_expired_check(self):
        self.assertEqual(f.assess(self.NAME, 1, self.NOW-7*f.DAY, self.NOW)["status"],
                         "review_due")

    def test_future_invalid(self):
        self.assertIsNone(f.age_days(self.NOW+1, self.NOW))

    def test_manual_warning_keys_unique(self):
        with patch.object(f, "discover", return_value=list(f.COMPONENTS)), \
             patch.object(f, "complete_history", return_value=True), \
             patch.object(f, "last_change", return_value=None):
            rows = f.issues()
        self.assertEqual(len(rows), len(f.COMPONENTS))
        self.assertEqual(len({r["id"] for r in rows}), len(rows))
        self.assertTrue(all(r["status"] == "warn" for r in rows))

    def test_unknown_component_rejected(self):
        with self.assertRaises(ValueError):
            f.last_change(".", "../other")


    def test_discover_tracked_modules_not_worktree_extras(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            def git(*args):
                return subprocess.run(["git", "-C", directory, *args],
                    check=True, capture_output=True, text=True)
            git("init", "-q")
            for name in ("module_777_example", "module_405_task_engine", "misc"):
                folder = root / "modules" / name
                folder.mkdir(parents=True)
                (folder / "README").write_text("demo")
            git("add", "modules")
            git("-c", "user.name=Test", "-c", "user.email=test@example.invalid",
                "commit", "-qm", "inventory")
            (root / "modules" / "module_999_untracked").mkdir()
            self.assertEqual(f.discover(root),
                ["module_405_task_engine", "module_777_example"])
            rows = f.collect(root)
            self.assertEqual(len(rows), 2)
            self.assertEqual(rows[0]["component_id"], "module_405_task_engine")
            self.assertFalse(rows[1]["priority_classified"])

    def test_shallow_history_unknown(self):
        with patch.object(f, "discover", return_value=[self.NAME]), \
             patch.object(f, "complete_history", return_value=False), \
             patch.object(f, "last_change") as history:
            row = f.collect(now=self.NOW)[0]
        history.assert_not_called()
        self.assertIsNone(row["code_age_days"])
        self.assertFalse(row["history_complete"])

    def test_inventory_failure_visible(self):
        with patch.object(f, "discover", return_value=None), \
             patch.object(f, "complete_history", return_value=False):
            rows = f.issues()
        self.assertIn("freshness.inventory", {r["id"] for r in rows})


if __name__ == "__main__":
    unittest.main()
