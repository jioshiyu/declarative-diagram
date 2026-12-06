"""The self-contained Task 1 model must stay valid."""
from __future__ import annotations

import unittest

from support import ROOT

from diagram_kit import check_path


class TrialModelTest(unittest.TestCase):
    def test_first_flow(self):
        result = check_path(ROOT / "trials" / "first-flow.yaml")
        self.assertTrue(result["ok"], result["violations"])
        self.assertEqual(result["metrics"]["nodes"], 3)
        self.assertEqual(result["metrics"]["edges"], 2)


if __name__ == "__main__":
    unittest.main()
