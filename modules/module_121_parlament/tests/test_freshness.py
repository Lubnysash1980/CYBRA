import sys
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
        with patch.object(f, "last_change", return_value=None):
            rows = f.issues()
        self.assertEqual(len(rows), len(f.COMPONENTS))
        self.assertEqual(len({r["id"] for r in rows}), len(rows))
        self.assertTrue(all(r["status"] == "warn" for r in rows))

    def test_unknown_component_rejected(self):
        with self.assertRaises(ValueError):
            f.last_change(".", "../other")


if __name__ == "__main__":
    unittest.main()
