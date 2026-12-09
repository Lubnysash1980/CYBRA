#!/usr/bin/env python3
"""Ledger escrow safety regression tests; never send real transactions."""
import importlib.util
import tempfile
import unittest
from pathlib import Path

SOURCE = Path(__file__).with_name("escrow.py")
spec = importlib.util.spec_from_file_location("cybra_escrow_safety", SOURCE)
escrow = importlib.util.module_from_spec(spec)
spec.loader.exec_module(escrow)

class EscrowSafetyTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.previous = escrow.DATA
        escrow.DATA = Path(self.temp.name)

    def tearDown(self):
        escrow.DATA = self.previous
        self.temp.cleanup()

    def test_no_direct_seller_funding(self):
        self.assertTrue(escrow.create("a", "buyer", "seller", 1)[0])
        self.assertFalse(escrow.fund_plan("a")[0])

    def test_no_release_without_verified_funding(self):
        escrow.create("b", "buyer", "seller", 1)
        self.assertFalse(escrow.release_plan("b")[0])

    def test_no_manual_funding_attestation(self):
        escrow.create("c", "buyer", "seller", 1)
        self.assertFalse(escrow.mark_funded("c", "unverified")[0])

    def test_duplicate_contract_id_rejected(self):
        self.assertTrue(escrow.create("d", "buyer", "seller", 1)[0])
        self.assertFalse(escrow.create("d", "buyer", "seller", 2)[0])

if __name__ == "__main__":
    unittest.main()
