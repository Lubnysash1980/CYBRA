import json
from pathlib import Path
import unittest
ROOT = Path(__file__).resolve().parents[1]
class LedgerPwaTests(unittest.TestCase):
    def test_manifest_route_and_scope(self):
        m = json.loads((ROOT/'ledger/manifest.webmanifest').read_text())
        self.assertEqual(m['start_url'], '/ledger/')
        self.assertEqual(m['scope'], '/ledger/')
        self.assertEqual(m['display'], 'standalone')
    def test_install_fallback_and_no_fake_transactions(self):
        js = (ROOT/'ledger/install.js').read_text()
        html = (ROOT/'ledger/index.html').read_text()
        self.assertIn('beforeinstallprompt', js)
        self.assertIn('Додати на головний екран', js)
        self.assertIn('Перекази вимкнено', html)
        self.assertNotIn('privateKey', js)
if __name__ == '__main__': unittest.main()
