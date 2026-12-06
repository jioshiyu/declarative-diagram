"""The public examples must stay valid IR and renderable."""
from __future__ import annotations

import unittest
from pathlib import Path

from support import EXAMPLES, run

from diagram_kit import check_path

EXAMPLES = Path(EXAMPLES)


class ExamplesTest(unittest.TestCase):
    def test_every_example_checks(self):
        files = sorted(EXAMPLES.rglob("*.yaml"))
        self.assertGreaterEqual(len(files), 5)
        for path in files:
            with self.subTest(example=path.name):
                result = check_path(path)
                self.assertTrue(result["ok"], result["violations"])

    def test_reimbursement_expands(self):
        import tempfile

        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "flow.svg"
            p = run("render", str(EXAMPLES / "reimbursement" / "flow.yaml"),
                    "--expand", "--out", str(out))
            self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
            text = out.read_text(encoding="utf-8")
            self.assertIn('data-node="apply_call/intake"', text)


if __name__ == "__main__":
    unittest.main()
