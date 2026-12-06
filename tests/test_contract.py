"""Contract table for semantic and geometry failures.

Each negative fixture must fail for the *specific* reason it was created for;
a generic non-zero exit is not enough.
"""
from __future__ import annotations

import unittest

from support import FIXTURES

from diagram_kit import check_path

D = FIXTURES / "diagram"

NEGATIVE = [
    ("bad-schema.yaml", "MODEL_UNKNOWN_KIND"),
    ("bad-schema.yaml", "MODEL_EDGE_ID_MISSING"),
    ("bad-missing-port.yaml", "MODEL_EDGE_PORT_MISSING"),
    ("bad-decision-labels.yaml", "MODEL_DECISION_LABEL_DUPLICATE"),
    ("bad-direction.yaml", "MODEL_DIRECTION_UNKNOWN"),
    ("bad-er-attrs.yaml", "MODEL_ER_ATTR_DUPLICATE"),
    ("bad-er-edge-kind.yaml", "MODEL_ER_EDGE_KIND"),
    ("bad-er-notation.yaml", "MODEL_NOTATION_UNKNOWN"),
    ("bad-fanin-spread.yaml", "MODEL_FANIN_SPREAD_INVALID"),
    ("bad-optimize-ports.yaml", "MODEL_OPTIMIZE_PORTS_INVALID"),
    ("bad-line-jumps.yaml", "MODEL_LINE_JUMPS_INVALID"),
    ("bad-lanes-cycle.yaml", "MODEL_LANE_PARENT_CYCLE"),
    ("bad-lanes-depth.yaml", "MODEL_LANE_DEPTH"),
    ("bad-lanes-duplicate.yaml", "MODEL_LANE_MEMBER_MULTI"),
    ("bad-lanes-parent.yaml", "MODEL_LANE_PARENT_HAS_NODES"),
    ("bad-lanes-unassigned.yaml", "MODEL_LANE_UNASSIGNED"),
    ("flow-fanin-plain.yaml", "ROUTE_EDGE_OVERLAP"),
]

OVERRIDES = [
    ("flow-linear.yaml", "bad-overrides-diagonal.yaml", "OVERRIDE_WAYPOINT_NOT_ORTHOGONAL"),
    ("flow-linear.yaml", "bad-overrides-unknown.yaml", "OVERRIDE_UNKNOWN_NODE"),
    ("er-chen-mn.yaml", "bad-er-overrides-diagonal.yaml", "OVERRIDE_WAYPOINT_NOT_ORTHOGONAL"),
    ("er-chen-mn.yaml", "bad-er-overrides-negative.yaml", "LAYOUT_NEGATIVE_COORD"),
]


class ContractTest(unittest.TestCase):
    def test_negative_fixtures_have_specific_codes(self):
        for name, code in NEGATIVE:
            with self.subTest(fixture=name, code=code):
                result = check_path(D / name)
                self.assertFalse(result["ok"])
                joined = "\n".join(result["violations"])
                self.assertIn(code, joined)

    def test_override_failures_have_specific_codes(self):
        for base, ov, code in OVERRIDES:
            with self.subTest(base=base, override=ov, code=code):
                result = check_path(D / base, overrides_path=D / ov)
                self.assertFalse(result["ok"])
                joined = "\n".join(result["violations"])
                self.assertIn(code, joined)

    def test_positive_decisions_are_labelled(self):
        result = check_path(D / "flow-branch-loop.yaml")
        self.assertTrue(result["ok"], result["violations"])
        labels = [e.get("label") for e in result["layout"]["edges"] if e.get("label")]
        self.assertIn("是", labels)
        self.assertIn("否", labels)


if __name__ == "__main__":
    unittest.main()
