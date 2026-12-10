"""Static integration contracts for Ledger route, asset synchronization and feature safety."""
import json
from pathlib import Path
import unittest
from html.parser import HTMLParser

ROOT = Path(__file__).resolve().parents[1]
LEDGER = ROOT / "ledger"

class AssetParser(HTMLParser):
    def __init__(self):
        super().__init__(); self.refs = []; self.ids = set()
    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if attrs.get("id"): self.ids.add(attrs["id"])
        if tag == "script" and attrs.get("src"): self.refs.append(attrs["src"])
        if tag == "link" and attrs.get("rel") == "manifest": self.refs.append(attrs["href"])

class LedgerSyncTests(unittest.TestCase):
    def test_route_manifest_synchronization(self):
        m = json.loads((LEDGER / "manifest.webmanifest").read_text(encoding="utf-8"))
        self.assertEqual(m["start_url"], m["id"])
        self.assertEqual(m["scope"], "/ledger/")
        self.assertTrue(m["start_url"].startswith(m["scope"]))

    def test_html_and_install_script_synchronization(self):
        parser = AssetParser()
        parser.feed((LEDGER / "index.html").read_text(encoding="utf-8"))
        for ref in parser.refs:
            self.assertTrue((LEDGER / ref).is_file(), ref)
        self.assertIn("install", parser.ids)
        self.assertIn("status", parser.ids)
        js = (LEDGER / "install.js").read_text(encoding="utf-8")
        self.assertIn("beforeinstallprompt", js)
        self.assertIn("appinstalled", js)

    def test_transaction_feature_stays_disabled_until_wallet_integration(self):
        html = (LEDGER / "index.html").read_text(encoding="utf-8")
        js = (LEDGER / "install.js").read_text(encoding="utf-8")
        self.assertIn("Перекази вимкнено", html)
        for forbidden in ("eth_sendTransaction", "wallet_sendTransaction", "privateKey"):
            self.assertNotIn(forbidden, html + js)

    def test_install_ui_has_fallback(self):
        js = (LEDGER / "install.js").read_text(encoding="utf-8")
        self.assertIn("Додати на головний екран", js)
        self.assertIn("prompt.userChoice", js)

if __name__ == "__main__": unittest.main()
