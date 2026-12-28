#!/usr/bin/env python3
"""Measure a fresh benchmark process; RSS is KiB on Linux, bytes on macOS."""
import json
import platform
import resource
import subprocess
import sys
import tempfile
import time
from pathlib import Path

with tempfile.TemporaryDirectory() as directory:
    start = time.perf_counter()
    result = subprocess.run([sys.argv[1], str(Path(directory) / "bench.db")],
                            text=True, capture_output=True, check=True, timeout=300)
    elapsed = time.perf_counter() - start
    rss = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss
    metrics = dict(line.split("=", 1) for line in result.stdout.splitlines() if "=" in line)
    print(json.dumps({"platform": platform.platform(), "wall_seconds": elapsed,
                      "peak_rss_bytes": rss if sys.platform == "darwin" else rss * 1024,
                      "metrics": metrics}, indent=2))
