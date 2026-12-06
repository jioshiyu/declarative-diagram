"""Release metadata consistency."""
from __future__ import annotations

import importlib.metadata
import unittest

from support import run

from diagram_kit import __version__


class VersionTest(unittest.TestCase):
    def test_package_version_matches_metadata(self):
        self.assertEqual(__version__, importlib.metadata.version("declarative-diagram"))

    def test_cli_version(self):
        p = run("--version")
        self.assertEqual(p.returncode, 0)
        self.assertIn(__version__, p.stdout)


if __name__ == "__main__":
    unittest.main()
