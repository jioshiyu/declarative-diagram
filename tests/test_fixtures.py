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
    "flow-auto-rl",
    "flow-auto-loop",
    "flow-port-offset",
    "flow-long-label",
    "flow-iso-shapes",
    "flow-predefined",
    "flow-spacing",
    "flow-constraints",
    "flow-fanin-spread",
    "flow-opt-ports",
    "flow-auto-order",
    "flow-auto-align",
    "flow-auto-same-rank",
    "flow-auto-spacing",
    "flow-auto-page-breaks",
    "flow-groups",
    "flow-groups-lr",
    "flow-groups-container",
    "flow-groups-container-nested",
    "flow-groups-nested",
    "flow-subflow",
    "flow-subflow-nested",
    "flow-subflow-groups",
    "flow-subflow-inner-groups",
    "flow-subflow-overlap-groups",
    "flow-lanes",
    "flow-lanes-lr",
    "flow-lanes-nested",
    "flow-lanes-bt",
    "flow-lanes-rl",
    "flow-same-rank",
    "flow-align",
    "flow-order",
    "flow-page-route",
    "flow-page-route-multi",
    "flow-page-route-long",
    "flow-lr-page-route",
    "flow-bt-linear",
    "flow-bt-branch",
    "flow-bt-groups",
    "flow-bt-loop",
    "flow-bt-loop-groups",
    "flow-bt-loop-simple",
    "flow-bt-fan-in-loops",
    "flow-bt-three-loops",
    "flow-bt-four-loops",
    "flow-bt-eight-loops",
    "flow-tb-cycle",
    "flow-rl-linear",
    "flow-rl-loop-simple",
    "flow-rl-fan-in-loops",
    "er-chen-mn",
    "er-chen-dense",
    "er-chen-attr-kinds",
    "er-chen-composite",
    "er-chen-rel-attr",
    "er-chen-weak",
    "er-crowsfoot",
    "er-crowsfoot-label",
    "er-crowsfoot-optional",
    "er-pages",
    "er-page-breaks",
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
