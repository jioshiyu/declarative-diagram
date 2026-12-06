"""Byte-level SVG goldens generated with a pinned DejaVu font.

The bundled font makes text metrics independent of the host font set. These
goldens are the public projection of the private engine's output; they are
intentionally byte-for-byte.
"""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

from support import FIXTURES, ROOT, run

GOLDEN = ROOT / "tests" / "golden"
FONT = ROOT / "tests" / "assets" / "DejaVuSans.ttf"
MODELS = ["flow-linear", "flow-branch", "flow-groups", "flow-loop",
          "er-chen", "er-crowsfoot"]


class GoldenTest(unittest.TestCase):
    @unittest.skipUnless(sys.platform == "win32",
                         "byte goldens use the Windows FreeType reference; see docs/release.md")
    def setUp(self):
        self.assertTrue(FONT.is_file(), f"missing pinned font: {FONT}")

    def test_single_page_goldens(self):
        for name in MODELS:
            with self.subTest(model=name), tempfile.TemporaryDirectory() as td:
                out = Path(td) / f"{name}.svg"
                p = run("render", str(FIXTURES / "golden" / f"{name}.yaml"),
                        "--font", str(FONT), "--out", str(out))
                self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
                self.assertEqual(out.read_bytes(), (GOLDEN / f"{name}.svg").read_bytes())

    def test_page_goldens(self):
        with tempfile.TemporaryDirectory() as td:
            p = run("render", str(FIXTURES / "golden" / "flow-page-route.yaml"),
                    "--font", str(FONT), "--page-height", "240",
                    "--page-route", "--out-dir", td)
            self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
            for i in (1, 2, 3):
                self.assertEqual((Path(td) / f"p{i}.svg").read_bytes(),
                                 (GOLDEN / f"flow-page-{i}.svg").read_bytes())

    def test_goldens_have_no_absolute_paths(self):
        for path in GOLDEN.glob("*.svg"):
            text = path.read_text(encoding="utf-8")
            self.assertNotIn("D:\\", text, path)
            self.assertNotIn("/home/", text, path)


if __name__ == "__main__":
    unittest.main()
