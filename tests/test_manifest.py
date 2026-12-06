"""Fixture manifest guard.

Every YAML under tests/fixtures/diagram must be declared as one of:

- green: must pass with no options;
- red: must fail with the declared code;
- override: only meaningful together with a base IR; must pass or fail with
  the declared code;
- special: needs explicit options (for example a crossing budget).

Adding a fixture without updating MANIFEST.yaml fails this test.
"""
from __future__ import annotations

import unittest

import yaml
from support import FIXTURES

from diagram_kit import check_path

D = FIXTURES / "diagram"
MANIFEST = D / "MANIFEST.yaml"


class ManifestTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = yaml.safe_load(MANIFEST.read_text(encoding="utf-8"))
        cls.green = set(cls.data.get("green") or [])
        cls.red = dict(cls.data.get("red") or {})
        cls.overrides = dict(cls.data.get("overrides") or {})
        cls.special = dict(cls.data.get("special") or {})
        cls.discovered = {p.relative_to(D).as_posix()
                          for p in D.rglob("*.yaml") if p != MANIFEST}
        cls.declared = cls.green | set(cls.red) | set(cls.overrides) | set(cls.special)

    def test_every_fixture_is_declared(self):
        missing = sorted(self.discovered - self.declared)
        extra = sorted(self.declared - self.discovered)
        self.assertEqual(missing, [], f"undeclared fixtures: {missing}")
        self.assertEqual(extra, [], f"manifest names a missing fixture: {extra}")

    def test_green_fixtures_pass(self):
        for rel in sorted(self.green):
            with self.subTest(fixture=rel):
                result = check_path(D / rel)
                self.assertTrue(result["ok"], result["violations"])

    def test_red_fixtures_fail_with_declared_code(self):
        for rel, code in sorted(self.red.items()):
            with self.subTest(fixture=rel, code=code):
                result = check_path(D / rel)
                self.assertFalse(result["ok"], rel)
                joined = "\n".join(result["violations"])
                self.assertIn(code, joined)

    def test_override_fixtures(self):
        for rel, spec in sorted(self.overrides.items()):
            base = D / spec["base"]
            expect = spec["expect"]
            with self.subTest(fixture=rel, base=spec["base"]):
                self.assertTrue(base.is_file(), f"missing base: {base}")
                result = check_path(base, overrides_path=D / rel)
                if expect == "green":
                    self.assertTrue(result["ok"], result["violations"])
                else:
                    self.assertFalse(result["ok"], rel)
                    self.assertIn(expect, "\n".join(result["violations"]))

    def test_special_fixtures(self):
        for rel, opts in sorted(self.special.items()):
            with self.subTest(fixture=rel, opts=opts):
                result = check_path(D / rel, max_crossings=int(opts.get("max_crossings", 0)))
                self.assertTrue(result["ok"], result["violations"])


if __name__ == "__main__":
    unittest.main()
