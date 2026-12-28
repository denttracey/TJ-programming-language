"""Regression checks for bounded execution and Linux timeout snapshots."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

RUNNER = Path(__file__).with_name("run_bounded.py")

class BoundedTests(unittest.TestCase):
    def run_child(self, code, *args, env=None):
        return subprocess.run([sys.executable, str(RUNNER), *args, "--",
                               sys.executable, "-c", code],
                              capture_output=True, env=env, timeout=15)

    def test_exit_status(self):
        self.assertEqual(self.run_child("raise SystemExit(7)").returncode, 7)
        self.assertEqual(self.run_child("print(42)").returncode, 0)

    @unittest.skipUnless(sys.platform.startswith("linux"), "Linux procfs")
    def test_timeout_snapshot(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = self.run_child("import time; time.sleep(10)", "--timeout", "0.3",
                                    env={**os.environ, "TJ_TIMEOUT_DIR": tmp})
            self.assertEqual(result.returncode, 124)
            snapshots = list(Path(tmp).glob("tj-timeout-*.txt"))
            self.assertEqual(len(snapshots), 1)
            self.assertIn("=== thread", snapshots[0].read_text())
            self.assertIn("wchan:", snapshots[0].read_text())

if __name__ == "__main__":
    unittest.main()
