#!/usr/bin/env python3
"""Static regression guard: Task Engine must not auto-apply staged patches."""
import ast
import unittest
from pathlib import Path

SOURCE = Path(__file__).with_name("engine.py")

class ParliamentGateTests(unittest.TestCase):
    def test_cycle_stages_before_apply(self):
        tree = ast.parse(SOURCE.read_text(encoding="utf-8"))
        cycle = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "cycle")
        source = ast.get_source_segment(SOURCE.read_text(encoding="utf-8"), cycle)
        self.assertIn('task["status"] = "awaiting_parliament_review"', source)
        self.assertIn('task["review_required"] = True', source)
        self.assertIn('continue\n\n        # APPLY', source)
        self.assertIn('ok, info = apply_task(task, sb)', source)

if __name__ == "__main__":
    unittest.main()
