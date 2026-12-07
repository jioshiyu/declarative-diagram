"""Non-rectangular shape boundaries used by port bridges."""
from __future__ import annotations

import unittest

from diagram_kit.shapes import anchor


class DiamondTest(unittest.TestCase):
    def test_side_anchors_are_on_the_diamond_boundary(self):
        w, h = 100.0, 60.0
        # left/right vertices
        self.assertEqual(anchor("decision", w, h, "left", 0.5), (0.0, 30.0))
        self.assertEqual(anchor("decision", w, h, "right", 0.5), (100.0, 30.0))
        # top/bottom vertices
        self.assertEqual(anchor("decision", w, h, "top", 0.5), (50.0, 0.0))
        self.assertEqual(anchor("decision", w, h, "bottom", 0.5), (50.0, 60.0))
        # left endpoints coincide with top/bottom vertices
        self.assertEqual(anchor("decision", w, h, "left", 0.0), (50.0, 0.0))
        self.assertEqual(anchor("decision", w, h, "left", 1.0), (50.0, 60.0))
        self.assertEqual(anchor("decision", w, h, "right", 0.0), (50.0, 0.0))
        self.assertEqual(anchor("decision", w, h, "right", 1.0), (50.0, 60.0))


class PreparationTest(unittest.TestCase):
    def test_side_anchors_follow_the_hexagon(self):
        w, h = 100.0, 60.0
        self.assertEqual(anchor("preparation", w, h, "left", 0.5), (0.0, 30.0))
        self.assertEqual(anchor("preparation", w, h, "right", 0.5), (100.0, 30.0))
        self.assertEqual(anchor("preparation", w, h, "left", 0.0), (18.0, 0.0))
        self.assertEqual(anchor("preparation", w, h, "right", 1.0), (82.0, 60.0))


if __name__ == "__main__":
    unittest.main()
