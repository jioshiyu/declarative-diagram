"""Determinism across independent CLI processes."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from support import FIXTURES, run

D = FIXTURES / "diagram"

MODELS = [
    "flow-linear.yaml",
    "flow-branch-loop.yaml",
    "flow-auto-ports.yaml",
    "flow-groups-container.yaml",
    "flow-bt-loop.yaml",
    "er-chen-mn.yaml",
    "er-crowsfoot.yaml",
]


class DeterminismTest(unittest.TestCase):
    def test_two_processes_are_byte_identical(self):
        for name in MODELS:
            with self.subTest(model=name), tempfile.TemporaryDirectory() as td:
                a, b = Path(td) / "a.svg", Path(td) / "b.svg"
                for out in (a, b):
                    p = run("render", str(D / name), "--out", str(out))
                    self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
                self.assertEqual(a.read_bytes(), b.read_bytes())

    def test_paginated_two_processes_are_byte_identical(self):
        with tempfile.TemporaryDirectory() as td:
            dirs = [Path(td) / "one", Path(td) / "two"]
            for d in dirs:
                p = run("render", str(D / "flow-page-route.yaml"),
                        "--page-height", "230", "--page-route", "--out-dir", str(d))
                self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
            p1 = [d / "p1.svg" for d in dirs]
            self.assertEqual(p1[0].read_bytes(), p1[1].read_bytes())
            self.assertEqual((dirs[0] / "p3.svg").read_bytes(),
                             (dirs[1] / "p3.svg").read_bytes())


if __name__ == "__main__":
    unittest.main()
