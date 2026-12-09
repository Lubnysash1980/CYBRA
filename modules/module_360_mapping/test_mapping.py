#!/usr/bin/env python3
"""Regression tests for mapping controller bootstrap and lookup."""
import importlib.util
import tempfile
import unittest
from pathlib import Path

SOURCE = Path(__file__).resolve().parent / "mapping.py"

class MappingTests(unittest.TestCase):
    def test_build_without_existing_data_directory(self):
        spec = importlib.util.spec_from_file_location("cybra_mapping_under_test", SOURCE)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        with tempfile.TemporaryDirectory() as temp:
            module.M = Path(temp) / "modules"
            module.M.mkdir()
            module.MAP_FILE = Path(temp) / "missing" / "data" / "mapping.json"
            output = module.build()
            self.assertTrue(module.MAP_FILE.is_file())
            self.assertEqual(output["total"], len(module.CORE_MAPPING))
            self.assertEqual(module.load()["total"], output["total"])
            self.assertIsNotNone(module.get("360"))
            self.assertTrue(module.critical())
            self.assertIn("by_controller", module.worker_report())
            self.assertIn("veto", module.parliament_report())

if __name__ == "__main__":
    unittest.main()
