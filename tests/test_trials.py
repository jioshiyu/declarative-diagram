"""The self-contained Task 1 model must stay valid."""
from __future__ import annotations

import re
import unittest

import yaml
from support import ROOT

from diagram_kit import check_path


class TrialModelTest(unittest.TestCase):
    def test_first_flow(self):
        result = check_path(ROOT / "trials" / "first-flow.yaml")
        self.assertTrue(result["ok"], result["violations"])
        self.assertEqual(result["metrics"]["nodes"], 3)
        self.assertEqual(result["metrics"]["edges"], 2)

    def test_packet_yaml_matches_the_file(self):
        packet = (ROOT / "trials" / "participant-packet.md").read_text(encoding="utf-8")
        block = re.search(r"## Task 1.*?```yaml\n(.*?)```", packet, re.S)
        self.assertIsNotNone(block, "Task 1 YAML block missing")
        self.assertEqual(yaml.safe_load(block.group(1)),
                         yaml.safe_load((ROOT / "trials" / "first-flow.yaml").read_text(encoding="utf-8")))


if __name__ == "__main__":
    unittest.main()
