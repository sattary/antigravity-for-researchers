"""Smoke test for the scaffolded project package."""

from __future__ import annotations

from pathlib import Path
import sys
import unittest

SRC = Path(__file__).resolve().parents[1] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

import project


class SmokeTests(unittest.TestCase):
    def test_package_version(self) -> None:
        self.assertIsInstance(project.__version__, str)
        self.assertTrue(project.__version__)


if __name__ == "__main__":
    unittest.main()
