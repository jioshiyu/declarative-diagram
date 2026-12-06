"""Feature-level tests for the extracted engine."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from support import FIXTURES, run, run_json

D = FIXTURES / "diagram"


class FeatureTest(unittest.TestCase):
    def test_branch_loop(self):
        rc, payload = run_json("check", str(D / "flow-branch-loop.yaml"))
        self.assertEqual(rc, 0, payload)
        m = payload["data"]["metrics"]
        self.assertEqual(m["crossing_count"], 0)
        self.assertEqual(m["overlap_count"], 0)
        self.assertEqual(m["orth_rate"], 100.0)
        self.assertEqual(payload["data"]["model"]["edges"], 6)

    def test_auto_ports(self):
        rc, payload = run_json("check", str(D / "flow-auto-ports.yaml"))
        self.assertEqual(rc, 0, payload)
        self.assertGreater(payload["data"]["model"]["auto_ports"], 0)

    def test_group_container(self):
        rc, payload = run_json("check", str(D / "flow-groups-container.yaml"))
        self.assertEqual(rc, 0, payload)
        self.assertGreaterEqual(payload["data"]["metrics"]["groups"], 1)
        self.assertEqual(payload["data"]["metrics"]["group_overlaps"], [])

    def test_override_pin(self):
        rc, payload = run_json("check", str(D / "flow-linear.yaml"),
                               "--overrides", str(D / "flow-linear.overrides.yaml"))
        self.assertEqual(rc, 0, payload)
        process = next(n for n in payload["data"]["layout"]["nodes"] if n["id"] == "process")
        self.assertEqual((process["x"], process["y"]), (300.0, 236.0))
        self.assertEqual(payload["data"]["overrides"]["locked"], ["process", "e2"])

    def test_subflow_and_external_source(self):
        rc, payload = run_json("check", str(D / "flow-subflow.yaml"))
        self.assertEqual(rc, 0, payload)
        self.assertIn("billing", payload["data"]["subgraphs"])
        rc, payload = run_json("check", str(D / "external" / "root.yaml"))
        self.assertEqual(rc, 0, payload)
        self.assertTrue(payload["data"]["subgraphs"]["billing"]["ok"])

    def test_er_dense_falls_back_to_crowsfoot(self):
        rc, payload = run_json("check", str(D / "er-chen-dense.yaml"))
        self.assertEqual(rc, 0, payload)
        self.assertEqual(payload["data"]["notation"], "crowsfoot")
        self.assertTrue(any("W_ER_ATTR_DENSE" in w for w in payload["data"]["warnings"]))

    def test_line_jumps_allow_one_crossing(self):
        rc, payload = run_json("check", str(D / "flow-line-jumps.yaml"), "--max-crossings", "1")
        self.assertEqual(rc, 0, payload)
        self.assertEqual(payload["data"]["metrics"]["crossing_count"], 1)

    def test_pagination_and_route(self):
        with tempfile.TemporaryDirectory() as td:
            p = run("render", str(D / "flow-page-route.yaml"), "--page-height", "230",
                    "--out-dir", td, "--page-route", "--json")
            self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
            payload = json.loads(p.stdout)
            self.assertEqual(len(payload["data"]["pages"]), 3)
            p1 = Path(payload["data"]["pages"][0]["out"]).read_text(encoding="utf-8")
            self.assertIn('data-page-route="out"', p1)
            self.assertIn("data-continuation", p1)
            for page in payload["data"]["pages"]:
                self.assertTrue(Path(page["out"]).is_file())

    def test_negative_codes_are_specific(self):
        rc, payload = run_json("check", str(D / "bad-missing-port.yaml"))
        self.assertEqual(rc, 1, payload)
        self.assertTrue(any("MODEL_EDGE_PORT_MISSING" in v
                            for v in payload["data"]["violations"]), payload)
        rc, payload = run_json("check", str(D / "flow-fanin-plain.yaml"))
        self.assertEqual(rc, 1, payload)
        self.assertTrue(any("ROUTE_EDGE_OVERLAP" in v
                            for v in payload["data"]["violations"]), payload)

    def test_diagonal_override_is_rejected(self):
        rc, payload = run_json("check", str(D / "flow-linear.yaml"),
                               "--overrides", str(D / "bad-overrides-diagonal.yaml"))
        self.assertEqual(rc, 1, payload)
        self.assertTrue(any("OVERRIDE_WAYPOINT_NOT_ORTHOGONAL" in v
                            for v in payload["data"]["violations"]), payload)

    def test_allow_dense_keeps_chen(self):
        rc, payload = run_json("check", str(D / "er-chen-dense.yaml"), "--allow-dense")
        self.assertEqual(rc, 0, payload)
        self.assertEqual(payload["data"]["notation"], "chen")

    def test_page_args_are_exclusive(self):
        with tempfile.TemporaryDirectory() as td:
            p = run("render", str(D / "flow-page-route.yaml"), "--page-height", "230",
                    "--out", str(Path(td) / "x.svg"))
            self.assertEqual(p.returncode, 2, p.stdout + p.stderr)
            self.assertFalse((Path(td) / "x.svg").exists())

    def test_page_route_requires_pagination(self):
        p = run("render", str(D / "flow-page-route.yaml"), "--page-route")
        self.assertEqual(p.returncode, 2, p.stdout + p.stderr)

    def test_page_break_none(self):
        with tempfile.TemporaryDirectory() as td:
            p = run("render", str(D / "flow-linear.yaml"), "--page-height", "200",
                    "--page-break", "none", "--out-dir", td)
            self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
            self.assertTrue((Path(td) / "p1.svg").is_file())


if __name__ == "__main__":
    unittest.main()
