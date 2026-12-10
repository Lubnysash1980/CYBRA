"""Read-only checks against an isolated proposal journal."""
import importlib.util
import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch

SOURCE = (Path(__file__).resolve().parents[1] / "modules" /
          "module_121_parlament" / "parliament.py")


class ProposalLookupTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        path = Path(temp.name) / "parliament.py"
        shutil.copyfile(SOURCE, path)
        spec = importlib.util.spec_from_file_location("parliament_lookup_test", path)
        self.core = importlib.util.module_from_spec(spec)
        with patch.object(sys, "path", sys.path.copy()), patch.dict(
            sys.modules, {"stream": None, "alerts": None}
        ):
            spec.loader.exec_module(self.core)

    def journal(self, *rows):
        self.core.PROPOSALS.write_text(
            "".join(json.dumps({"pid": pid, "status": status}) + "\n"
                    for pid, status in rows), encoding="utf-8"
        )

    def test_missing_journal(self):
        self.assertIsNone(self.core.get_proposal("a"))

    def test_single_entry(self):
        self.journal(("a", "open"))
        self.assertEqual(self.core.get_proposal("a"), self.core.proposals()[0])

    def test_unknown_id_in_existing_journal(self):
        self.journal(("b", "open"))
        self.assertIsNone(self.core.get_proposal("a"))

    def test_latest_entry_matches_summary(self):
        self.journal(("a", "open"), ("a", "approved"))
        self.assertEqual(self.core.get_proposal("a"), self.core.proposals("approved")[0])

    def test_interleaved_histories(self):
        self.journal(("a", "open"), ("b", "open"), ("a", "approved"),
                     ("c", "open"), ("b", "vetoed"))
        self.assertEqual(
            [self.core.get_proposal(k)["status"] for k in ("a", "b", "c")],
            ["approved", "vetoed", "open"],
        )


    def prepare_hint(self, status, expires):
        # A vote is already present. A terminal decision must override the tally.
        start = {"pid": "a", "status": "open", "expires": expires,
                 "quorum_percent": 60, "approval_percent": 51}
        rows = [start]
        if status != "open":
            rows.append(dict(start, status=status))
        self.core.PROPOSALS.write_text(
            "".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
        self.core.MEMBERS.write_text(json.dumps({"members": [
            {"addr": "fixture", "active": True, "weight": 1}
        ]}), encoding="utf-8")
        self.core.VOTES.write_text(json.dumps(
            {"pid": "a", "voter": "fixture", "choice": "yes"}
        ) + "\n", encoding="utf-8")

    def test_hint_approved_before_deadline(self):
        self.prepare_hint("approved", 200)
        with patch.object(self.core, "_now", return_value=100):
            self.assertEqual(self.core.next_step_hint("a"), "пропозицію схвалено")

    def test_hint_vetoed_after_deadline(self):
        self.prepare_hint("vetoed", 50)
        with patch.object(self.core, "_now", return_value=100):
            self.assertEqual(self.core.next_step_hint("a"), "накладено вето")

    def test_hint_open_before_deadline(self):
        self.prepare_hint("open", 200)
        with patch.object(self.core, "_now", return_value=100):
            self.assertEqual(self.core.next_step_hint("a"), "готово до close")

    def test_hint_open_after_deadline(self):
        self.prepare_hint("open", 50)
        with patch.object(self.core, "_now", return_value=100):
            self.assertEqual(self.core.next_step_hint("a"), "прострочено — закрий або перествори")

    def test_hint_missing(self):
        self.assertEqual(self.core.next_step_hint("missing"), "?")


if __name__ == "__main__":
    unittest.main()
