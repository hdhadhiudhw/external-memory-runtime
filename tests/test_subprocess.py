"""Run the offline demo in a REAL subprocess with a hostile console encoding.

Why this file exists: on Windows the default console encoding is cp1252, and
`python -m runtime demo` prints Chinese + emoji. That crash (UnicodeEncodeError)
did not show up in the normal test suite, because pytest's capsys replaces
sys.stdout and never walks the real encoding path. In-process tests were green
while CI's windows legs were red.

So this test deliberately:
  * starts a subprocess (same path a user takes),
  * sets PYTHONIOENCODING=cp1252 / PYTHONUTF8=0,
  * and requires exit code 0 plus the "6/6" line.

It is slow-ish (two processes) but it is the only thing that pins this bug.
"""
from __future__ import annotations

import os
import subprocess
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def run_demo(extra_env: dict | None = None) -> subprocess.CompletedProcess:
    env = dict(os.environ)
    env.pop("PYTHONIOENCODING", None)
    env.pop("PYTHONUTF8", None)
    if extra_env:
        env.update(extra_env)
    return subprocess.run(
        [sys.executable, "-m", "runtime", "demo"],
        cwd=ROOT, env=env, capture_output=True, text=True,
        encoding="utf-8", errors="replace", timeout=120,
    )


class DemoSubprocessTest(unittest.TestCase):
    def test_demo_runs_in_subprocess(self):
        r = run_demo()
        self.assertEqual(r.returncode, 0, r.stderr[-800:])
        self.assertIn("6/6", r.stdout)

    def test_demo_survives_cp1252_console(self):
        """The regression: a non-UTF8 console must not crash the CLI."""
        r = run_demo({"PYTHONIOENCODING": "cp1252", "PYTHONUTF8": "0"})
        self.assertEqual(r.returncode, 0, r.stderr[-800:])
        self.assertIn("6/6", r.stdout)


if __name__ == "__main__":
    unittest.main()
