"""Public smoke and contract tests for the standalone package."""
from __future__ import annotations

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from support import EXAMPLES, FIXTURES, run, run_json

from diagram_kit import __version__
from diagram_kit.cli import cmd_doctor

FLOW = str(EXAMPLES / "basic" / "flow.yaml")
CHEN = str(EXAMPLES / "er" / "chen.yaml")
CF = str(EXAMPLES / "er" / "crowsfoot.yaml")


class CliTest(unittest.TestCase):
    def test_version(self):
        p = run("--version")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn(__version__, p.stdout)

    def test_doctor(self):
        rc, payload = run_json("doctor")
        self.assertEqual(rc, 0, payload)
        self.assertTrue(payload["ok"])
        self.assertTrue(payload["data"]["node"])
        self.assertTrue(payload["data"]["elkjs"])
        self.assertTrue(payload["data"]["temp_writable"])

    def test_doctor_explains_missing_environment(self):
        buf = io.StringIO()
        with patch("diagram_kit.elk.find_node", return_value=None),              patch("diagram_kit.elk.find_elkjs", return_value=None),              contextlib.redirect_stdout(buf):
            rc = cmd_doctor(SimpleNamespace(json=True))
        self.assertEqual(rc, 3)
        payload = json.loads(buf.getvalue())
        self.assertFalse(payload["ok"])
        self.assertTrue(any("Node.js" in a for a in payload["data"]["next_actions"]))
        self.assertTrue(any("npm install elkjs" in a for a in payload["data"]["next_actions"]))

    def test_check_flow(self):
        rc, payload = run_json("check", FLOW)
        self.assertEqual(rc, 0, payload)
        self.assertTrue(payload["ok"])
        m = payload["data"]["metrics"]
        self.assertEqual(m["orth_rate"], 100.0)
        self.assertEqual(m["crossing_count"], 0)
        self.assertEqual(m["overlap_count"], 0)
        self.assertEqual(m["penetrations"], [])

    def test_check_er(self):
        rc, payload = run_json("check", CHEN)
        self.assertEqual(rc, 0, payload)
        self.assertEqual(payload["data"]["model"]["kind"], "er")
        self.assertEqual(payload["data"]["notation"], "chen")

    def test_bad_kind_is_specific(self):
        rc, payload = run_json("check", str(FIXTURES / "bad-kind.yaml"))
        self.assertEqual(rc, 1, payload)
        self.assertFalse(payload["ok"])
        self.assertTrue(any("MODEL_KIND_UNKNOWN" in v
                            for v in payload["data"]["violations"]), payload)

    def test_scene(self):
        rc, payload = run_json("scene", FLOW)
        self.assertEqual(rc, 0, payload)
        sc = payload["data"]["scene"]
        self.assertEqual(sc["schema"], "diagram-scene/v1")
        ids = {e["id"] for e in sc["elements"]}
        self.assertIn("node:start", ids)
        self.assertIn("edge:e1", ids)

    def test_er_scene_and_file_output(self):
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "er.scene.json"
            rc, payload = run_json("scene", CHEN, "--out", str(out))
            self.assertEqual(rc, 0, payload)
            self.assertTrue(out.is_file())
            saved = json.loads(out.read_text(encoding="utf-8"))
            self.assertEqual(saved["schema"], "diagram-scene/v1")
            kinds = {e["kind"] for e in saved["elements"]}
            self.assertIn("attribute", kinds)
            self.assertIn("connector", kinds)

    def test_independent_check(self):
        rc, payload = run_json("check", FLOW, "--independent")
        self.assertEqual(rc, 0, payload)
        ind = payload["data"]["independent"]
        self.assertTrue(ind["agree"], ind)
        self.assertEqual(ind["independent"]["orth_rate"], 100.0)
        self.assertEqual(ind["independent"]["penetrations"], [])


class RenderTest(unittest.TestCase):
    def test_render_and_determinism(self):
        with tempfile.TemporaryDirectory() as td:
            a = Path(td) / "a.svg"
            b = Path(td) / "b.svg"
            for out in (a, b):
                p = run("render", FLOW, "--out", str(out))
                self.assertEqual(p.returncode, 0, p.stderr)
                self.assertTrue(out.is_file())
            self.assertEqual(a.read_bytes(), b.read_bytes())
            text = a.read_text(encoding="utf-8")
            self.assertIn('data-edge="e1"', text)
            self.assertIn('data-node="start"', text)

    def test_render_er(self):
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "er.svg"
            p = run("render", CHEN, "--out", str(out))
            self.assertEqual(p.returncode, 0, p.stderr)
            text = out.read_text(encoding="utf-8")
            self.assertIn("Student", text)
            self.assertIn("data-attr", text)
            p = run("render", CF, "--out", str(Path(td) / "cf.svg"))
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertIn("customer", (Path(td) / "cf.svg").read_text(encoding="utf-8"))

    def test_failed_render_writes_nothing(self):
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "bad.svg"
            p = run("render", str(FIXTURES / "bad-kind.yaml"), "--out", str(out))
            self.assertEqual(p.returncode, 1, p.stdout + p.stderr)
            self.assertFalse(out.exists())

    def test_batch(self):
        with tempfile.TemporaryDirectory() as td:
            p = run("batch", str(EXAMPLES), "--render", "--out-dir", td, "--jobs", "2", "--json")
            self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
            payload = json.loads(p.stdout)
            self.assertTrue(payload["ok"])
            self.assertEqual(payload["data"]["summary"]["failed"], 0)
            self.assertEqual(payload["data"]["summary"]["outputs"],
                             len(list(Path(EXAMPLES).rglob("*.yaml"))))
            self.assertTrue((Path(td) / "basic" / "flow.svg").is_file())


if __name__ == "__main__":
    unittest.main()
