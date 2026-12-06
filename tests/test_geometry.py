"""Geometry-focused fixtures: page-route + groups, lane titles, ER symbols."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from support import FIXTURES, run, run_json

D = FIXTURES / "diagram"


class PageRouteGroupTest(unittest.TestCase):
    def test_page_route_respects_foreign_and_own_groups(self):
        for name, pages in (("flow-groups", 2), ("flow-groups-container", 3)):
            with self.subTest(fixture=name), tempfile.TemporaryDirectory() as td:
                p = run("render", str(D / f"{name}.yaml"), "--page-height", "180",
                        "--page-route", "--out-dir", td, "--json")
                self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
                payload = json.loads(p.stdout)
                self.assertEqual(len(payload["data"]["pages"]), pages)
                route = payload["data"]["page_route"]
                self.assertTrue(route["applied"], route)
                self.assertTrue(route["audit"]["ok"], route["audit"])
                self.assertEqual(route["audit"]["route_group_crossings"], 0)


class LaneTitleTest(unittest.TestCase):
    def test_tb_long_lane_title_is_rendered_and_fits(self):
        rc, payload = run_json("check", str(D / "flow-lanes-long-label.yaml"))
        self.assertEqual(rc, 0, payload)
        m = payload["data"]["metrics"]
        self.assertEqual(m["lanes"], 2)
        self.assertEqual(m["lane_overlaps"], [])
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "lane.svg"
            p = run("render", str(D / "flow-lanes-long-label.yaml"), "--out", str(out))
            self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
            text = out.read_text(encoding="utf-8")
            self.assertIn('data-lane-label="customer"', text)
            self.assertIn('data-lane-header="customer"', text)

    def test_lr_long_lane_title_wraps(self):
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "lane.svg"
            p = run("render", str(D / "flow-lanes-lr-long-label.yaml"), "--out", str(out))
            self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
            text = out.read_text(encoding="utf-8")
            self.assertIn('data-lane-label="front"', text)
            self.assertIn("<tspan", text)


class ErSymbolTest(unittest.TestCase):
    def test_crowfoot_symbols_do_not_collide(self):
        rc, payload = run_json("check", str(D / "er-crowsfoot-optional.yaml"))
        self.assertEqual(rc, 0, payload)
        m = payload["data"]["metrics"]
        self.assertGreater(m["symbols"], 0)
        self.assertEqual(m["symbol_text_collisions"], [])
        self.assertEqual(m["symbol_overlaps"], [])
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "er.svg"
            p = run("render", str(D / "er-crowsfoot-optional.yaml"), "--out", str(out))
            self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
            text = out.read_text(encoding="utf-8")
            self.assertGreaterEqual(text.count("data-cardinality"), 2)
            self.assertGreaterEqual(text.count('data-decoration="1"'), 1)

    def test_chen_cardinality_text_has_boxes(self):
        rc, payload = run_json("check", str(D / "er-chen-mn.yaml"))
        self.assertEqual(rc, 0, payload)
        self.assertEqual(payload["data"]["metrics"]["cardinalities"], 2)
        self.assertGreater(payload["data"]["metrics"]["texts"], 0)


if __name__ == "__main__":
    unittest.main()
