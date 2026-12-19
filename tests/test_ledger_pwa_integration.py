"""Integration checks for Ledger PWA assets and safe transaction boundary."""
import json
from pathlib import Path
from html.parser import HTMLParser
import unittest

ROOT = Path(__file__).resolve().parents[1] / "ledger"

class PageParser(HTMLParser):
    def __init__(self):
        super().__init__(); self.manifests=[]; self.scripts=[]; self.ids=set()
    def handle_starttag(self, tag, attrs):
        a=dict(attrs)
        if tag=="link" and a.get("rel")=="manifest": self.manifests.append(a.get("href"))
        if tag=="script" and a.get("src"): self.scripts.append(a["src"])
        if a.get("id"): self.ids.add(a["id"])

class LedgerPwaIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.page=PageParser(); cls.page.feed((ROOT/"index.html").read_text(encoding="utf-8"))
        cls.manifest=json.loads((ROOT/"manifest.webmanifest").read_text(encoding="utf-8"))
        cls.js=(ROOT/"install.js").read_text(encoding="utf-8")

    def test_html_references_existing_assets(self):
        self.assertEqual(self.page.manifests, ["./manifest.webmanifest"])
        self.assertIn("./install.js", self.page.scripts)
        for asset in self.page.manifests+self.page.scripts:
            self.assertTrue((ROOT/asset).is_file(), asset)

    def test_install_ui_contract(self):
        self.assertIn("install", self.page.ids)
        self.assertIn("status", self.page.ids)
        self.assertIn("beforeinstallprompt", self.js)
        self.assertIn("appinstalled", self.js)
        self.assertIn("prompt.userChoice", self.js)

    def test_manifest_is_scoped_to_ledger(self):
        self.assertEqual(self.manifest["id"], "/ledger/")
        self.assertEqual(self.manifest["start_url"], "/ledger/")
        self.assertEqual(self.manifest["scope"], "/ledger/")
        self.assertEqual(self.manifest["display"], "standalone")

    def test_no_unverified_transaction_controls(self):
        html=(ROOT/"index.html").read_text(encoding="utf-8")
        self.assertIn("Перекази вимкнено", html)
        self.assertNotIn("eth_sendTransaction", html+self.js)
        self.assertNotIn("wallet_sendTransaction", html+self.js)

if __name__=="__main__": unittest.main()
