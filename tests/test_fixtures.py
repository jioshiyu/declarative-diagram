"""Conformance over representative positive fixtures.

These are in-process checks; the CLI contract is covered separately.
"""
from __future__ import annotations

import unittest

from support import FIXTURES

from diagram_kit import check_path

D = FIXTURES / "diagram"

GOOD = [
    "flow-linear",
    "flow-branch-loop",
    "flow-branch-loop-lr",
    "flow-auto-ports",
    "flow-auto-bt",
    "flow-port-offset",
    "flow-long-label",
    "flow-iso-shapes",
    "flow-groups",
    "flow-groups-container",
    "flow-groups-nested",
    "flow-subflow",
    "flow-lanes",
    "flow-lanes-lr",
    "flow-same-rank",
    "flow-align",
    "flow-order",
    "flow-page-route",
    "flow-bt-loop",
    "flow-bt-loop-groups",
    "er-chen-mn",
    "er-chen-dense",
    "er-crowsfoot",
    "er-crowsfoot-label",
    "er-chen-weak",
    "er-pages",
]


class FixtureConformanceTest(unittest.TestCase):
    def test_positive_fixtures(self):
        failures = []
        for name in GOOD:
            path = D / f"{name}.yaml"
            result = check_path(path)
            if not result["ok"]:
                failures.append((name, result["violations"][:5]))
        self.assertEqual(failures, [])

    def test_external_source(self):
        result = check_path(D / "external" / "root.yaml")
        self.assertTrue(result["ok"], result["violations"])
        self.assertTrue(result["subgraphs"]["billing"]["ok"])


if __name__ == "__main__":
    unittest.main()
