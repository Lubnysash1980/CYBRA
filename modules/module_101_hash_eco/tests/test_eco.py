#!/usr/bin/env python3
"""Isolated regression tests for Hash Ecosystem: no live transactions."""
import importlib.util
import hashlib
import json
import unittest
from pathlib import Path
from unittest.mock import patch

SOURCE = Path(__file__).resolve().parents[1] / "eco.py"
spec = importlib.util.spec_from_file_location("hash_eco_under_test", SOURCE)
eco = importlib.util.module_from_spec(spec)
spec.loader.exec_module(eco)

class HashEcosystemTests(unittest.TestCase):
    def setUp(self):
        self.patches = [
            patch.object(eco, "layer_cascade", return_value="a"*64),
            patch.object(eco, "layer_contracts", return_value="b"*64),
            patch.object(eco, "layer_health", return_value=("c"*64, {"gate": True})),
            patch.object(eco, "layer_parliament", return_value=("d"*64, {})),
        ]
        for p in self.patches: p.start()
        self.addCleanup(lambda: [p.stop() for p in self.patches])
    def test_deterministic_master(self):
        a, b = eco.layers(), eco.layers()
        self.assertEqual(a["master"], b["master"])
        self.assertTrue(a["verified"])
    def test_master_recomputable_from_export(self):
        record = eco.layers()
        v = record["layers"]
        expected = hashlib.sha256(json.dumps(dict(cascade=v["1_cascade"], contracts=v["2_contracts"], health_gate=v["3_health_gate"], parliament=v["4_parliament"]), sort_keys=True).encode()).hexdigest()
        self.assertEqual(record["master"], expected)
    def test_reject_tampered_master(self):
        record = eco.layers()
        record["master"] = "0"*64
        with self.assertRaisesRegex(ValueError, "Master hash mismatch"): eco.verify_export(record)
    def test_reject_zero_fallback(self):
        record = eco.layers()
        record["layers"]["1_cascade"] = "0"*64
        with self.assertRaisesRegex(ValueError, "zero"): eco.verify_export(record)
    def test_reject_missing_layer(self):
        record = eco.layers()
        del record["layers"]["2_contracts"]
        with self.assertRaisesRegex(ValueError, "Missing"): eco.verify_export(record)
    def test_reject_invalid_hex(self):
        record = eco.layers()
        record["layers"]["4_parliament"] = "z"*64
        with self.assertRaisesRegex(ValueError, "malformed"): eco.verify_export(record)

if __name__ == "__main__": unittest.main()
