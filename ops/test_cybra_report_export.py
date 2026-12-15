import fcntl
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

spec = importlib.util.spec_from_file_location("report_export", Path(__file__).with_name("cybra-report-export.py"))
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)


class TestExport(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.state = Path(self.tmp.name)
        self.report = dict(schema=1, scope="local Actions evidence only", status="NOT_AVAILABLE", hub="UNKNOWN", ledger="UNKNOWN", board="UNKNOWN", autostake="UNKNOWN", production_ready=False, board_published=False, golden_smart_dump="NOT_PROMOTED")
        self.final = self.state / "reports/cybra-actions.json"

    def export(self):
        return m.export(self.state, lambda _: self.report)

    def test_publish(self):
        self.assertEqual(self.export(), 0)
        self.assertEqual(json.loads(self.final.read_text()), self.report)
        self.assertEqual(self.final.stat().st_mode & 0o777, 0o600)

    def test_replace(self):
        self.export()
        self.report['status'] = 'INVALID_EVIDENCE'
        self.export()
        self.assertEqual(json.loads(self.final.read_text())['status'], 'INVALID_EVIDENCE')
        self.assertEqual(list(self.final.parent.iterdir()), [self.final])

    def test_busy(self):
        self.export()
        old = self.final.read_bytes()
        self.report['status'] = 'STALE_RUN'
        with (self.state / 'verification.lock').open('a') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.assertEqual(self.export(), 75)
        self.assertEqual(self.final.read_bytes(), old)

    def test_watchdog_busy(self):
        with (self.state / 'watchdog.lock').open('a') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.assertEqual(self.export(), 75)
        self.assertFalse(self.final.exists())

    def test_secret_field(self):
        self.report['secret'] = 'do not export'
        with self.assertRaises(ValueError): self.export()
        self.assertFalse(self.final.exists())

    def test_production(self):
        self.report['production_ready'] = True
        with self.assertRaises(ValueError): self.export()

    def test_symlink(self):
        self.final.parent.mkdir(mode=0o700)
        other = self.state / 'other'
        other.write_text('keep')
        self.final.symlink_to(other)
        with self.assertRaises(ValueError): self.export()
        self.assertEqual(other.read_text(), 'keep')

    def test_invalid_sha(self):
        self.report['hub_commit'] = 'not a SHA'
        with self.assertRaises(ValueError): self.export()

    def test_private_dir(self):
        self.final.parent.mkdir(mode=0o755)
        self.final.parent.chmod(0o755)
        with self.assertRaises(ValueError): self.export()

    def test_invalid_lane(self):
        self.report['hub'] = 'unknown value'
        with self.assertRaises(ValueError): self.export()

if __name__ == '__main__': unittest.main()
