"""Isolated CYBRA runtime regression tests; no production jobs are executed."""
import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

SOURCE = Path(__file__).resolve().parents[1] / "modules/module_370_runtime/runtime.py"
spec = importlib.util.spec_from_file_location("cybra_runtime_under_test", SOURCE)
runtime = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runtime)


class RuntimeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        self.patches = [
            patch.object(runtime, "JOBS_DIR", root / "jobs"),
            patch.object(runtime, "DONE_DIR", root / "done"),
            patch.object(runtime, "FAILED_DIR", root / "failed"),
            patch.object(runtime, "LOG", root / "runtime.log"),
        ]
        for p in self.patches:
            p.start()
            self.addCleanup(p.stop)
        runtime.JOBS_DIR.mkdir()

    def submit(self, name, cmd, retry=0):
        jid = runtime.submit_job(name, cmd, retry=retry)
        return jid, runtime.JOBS_DIR / (jid + ".json")

    def test_success_moves_job_to_done(self):
        jid, source = self.submit("success", f"{sys.executable} -c 'print(123)'")
        self.assertTrue(runtime.cycle_single())
        self.assertFalse(source.exists())
        done = json.loads((runtime.DONE_DIR / (jid + ".json")).read_text())
        self.assertEqual((done["state"], done["rc"]), ("done", 0))

    def test_failure_is_recorded_not_silently_dropped(self):
        jid, source = self.submit("failure", f"{sys.executable} -c 'import sys;sys.exit(7)'")
        self.assertTrue(runtime.cycle_single())
        self.assertFalse(source.exists())
        failed = json.loads((runtime.FAILED_DIR / (jid + ".json")).read_text())
        self.assertEqual((failed["state"], failed["rc"]), ("failed", 7))

    def test_retry_then_failure(self):
        jid, source = self.submit("retry", f"{sys.executable} -c 'import sys;sys.exit(8)'", retry=1)
        runtime.cycle_single()
        self.assertEqual(json.loads(source.read_text())["retries"], 1)
        runtime.cycle_single()
        self.assertFalse(source.exists())
        self.assertEqual(json.loads((runtime.FAILED_DIR / (jid + ".json")).read_text())["state"], "failed")

    def test_empty_queue_is_noop(self):
        self.assertFalse(runtime.cycle_single())
        self.assertEqual(runtime.stats(), {"queued": 0, "done": 0, "failed": 0})


if __name__ == "__main__":
    unittest.main()
