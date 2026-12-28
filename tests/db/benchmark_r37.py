#!/usr/bin/env python3
"""Run isolated database sizes with runtime allocation/GC profiling."""
import json
import os
from pathlib import Path
import platform
import resource
import subprocess
import sys
import tempfile
import time

with tempfile.TemporaryDirectory() as directory:
    for size in (1000, 10000):
        env = dict(os.environ, TJ_RUNTIME_PROFILE="1")
        start = time.perf_counter()
        p = subprocess.run([sys.argv[1], str(Path(directory)/f"{size}.db"), str(size)],
                           capture_output=True, text=True, check=True, timeout=600, env=env)
        metrics = dict(line.split("=", 1) for line in p.stdout.splitlines() if "=" in line)
        # Each child reports its own runtime profile. RSS is the maximum across
        # children on this platform, so report the cumulative high-water mark.
        rss = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss
        print(json.dumps({"rows": size, "platform": platform.platform(),
                          "wall_seconds": time.perf_counter()-start,
                          "child_peak_rss_high_water_bytes": rss if sys.platform=="darwin" else rss*1024,
                          "metrics": metrics, "runtime_profile": p.stderr.splitlines()}))
