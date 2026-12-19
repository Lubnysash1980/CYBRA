"""Fail-closed security checks for the Ledger wallet integration boundary.

These are contract tests, not a wallet penetration test or transaction simulation.
"""
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1] / "ledger"

class WalletSecurityBoundaryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = (ROOT / "index.html").read_text(encoding="utf-8")
        cls.js = (ROOT / "install.js").read_text(encoding="utf-8")
        cls.code = cls.html + "\n" + cls.js

    def test_no_unverified_transfer_controls(self):
        self.assertIn("Перекази вимкнено", self.html)
        for api in ("eth_sendTransaction", "wallet_sendTransaction", "eth_signTransaction"):
            with self.subTest(api=api):
                self.assertNotIn(api, self.code)

    def test_no_embedded_wallet_secrets(self):
        for secret in ("privateKey", "mnemonic", "seedPhrase", "localStorage.setItem"):
            with self.subTest(secret=secret):
                self.assertNotIn(secret, self.code)

    def test_no_automatic_wallet_connection_or_signature(self):
        for request in ("eth_requestAccounts", "personal_sign", "eth_signTypedData"):
            with self.subTest(request=request):
                self.assertNotIn(request, self.code)

    def test_security_gate_requires_wallet_implementation_before_transfers(self):
        # When a wallet is implemented, this test must be replaced with
        # transaction confirmation, chain-ID, address, replay, and rejection tests.
        self.assertIn("Транзакції доступні лише після інтеграції перевіреного гаманця", self.html)

if __name__ == "__main__":
    unittest.main()
