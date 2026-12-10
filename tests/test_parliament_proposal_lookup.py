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


if __name__ == "__main__":
    unittest.main()
