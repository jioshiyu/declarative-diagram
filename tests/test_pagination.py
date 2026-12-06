"""Pagination contract for flowcharts and ER."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from support import FIXTURES, run

D = FIXTURES / "diagram"


def _pages(path: Path) -> list[Path]:
    return sorted(path.glob("p*.svg"), key=lambda p: int(p.stem[1:]))


class PaginationTest(unittest.TestCase):
    def test_vertical_pages_and_route_connectors(self):
        with tempfile.TemporaryDirectory() as td:
            p = run("render", str(D / "flow-page-route.yaml"), "--page-height", "230",
                    "--page-route", "--out-dir", td, "--json")
            self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
            payload = json.loads(p.stdout)
            self.assertEqual(len(payload["data"]["pages"]), 3)
            pages = _pages(Path(td))
            self.assertEqual(len(pages), 3)
            p1 = pages[0].read_text(encoding="utf-8")
            p3 = pages[-1].read_text(encoding="utf-8")
            self.assertIn('data-page-route="out"', p1)
            self.assertIn('data-page-route="in"', p3)
            self.assertIn("data-continuation", p1)

    def test_long_edge_through_pages(self):
        with tempfile.TemporaryDirectory() as td:
            p = run("render", str(D / "flow-page-route-long.yaml"),
                    "--page-height", "230", "--out-dir", td, "--json")
            self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
            self.assertEqual(len(json.loads(p.stdout)["data"]["pages"]), 4)

    def test_horizontal_columns(self):
        with tempfile.TemporaryDirectory() as td:
            p = run("render", str(D / "flow-lr-long.yaml"), "--page-width", "500",
                    "--out-dir", td, "--json")
            self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
            self.assertEqual(len(json.loads(p.stdout)["data"]["pages"]), 2)
            self.assertTrue((Path(td) / "p1.svg").is_file())

    def test_er_pages(self):
        with tempfile.TemporaryDirectory() as td:
            p = run("render", str(D / "er-pages.yaml"), "--page-height", "420",
                    "--out-dir", td, "--json")
            self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
            self.assertEqual(len(json.loads(p.stdout)["data"]["pages"]), 4)

    def test_bt_pages(self):
        with tempfile.TemporaryDirectory() as td:
            p = run("render", str(D / "flow-bt-linear.yaml"), "--page-height", "120",
                    "--out-dir", td, "--json")
            self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
            self.assertEqual(len(json.loads(p.stdout)["data"]["pages"]), 3)

    def test_page_break_edges(self):
        with tempfile.TemporaryDirectory() as td:
            p = run("render", str(D / "flow-page-breaks.yaml"), "--page-height", "200",
                    "--page-break", "edges", "--out-dir", td, "--json")
            self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
            self.assertEqual(len(json.loads(p.stdout)["data"]["pages"]), 5)

    def test_failed_check_writes_no_pages(self):
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "pages"
            p = run("render", str(FIXTURES / "bad-kind.yaml"), "--page-height", "200",
                    "--out-dir", str(out))
            self.assertEqual(p.returncode, 2, p.stdout + p.stderr)
            self.assertFalse(out.exists())


if __name__ == "__main__":
    unittest.main()
