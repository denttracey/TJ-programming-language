#!/usr/bin/env python3
"""Measure native GUI updates, with executable size and sampled RSS."""

import argparse
import os
from pathlib import Path
import platform
import statistics
import subprocess
import sys
import tempfile
import threading
import time

ROOT = Path(__file__).resolve().parents[1]
ENV = dict(
    os.environ, TJ_PATH=str(ROOT), TJ_COMPILER_WORKERS="auto",
    TJ_GC_MODE="generational", TJ_GC_NURSERY_BYTES="33554432", TJ_GC_STRESS_EVERY="0",
)


def sample_rss(pid, stop, samples):
    # Polling provides a sampled resident size, not the OS high-water mark.
    while not stop.is_set():
        try:
            result = subprocess.run(
                ["ps", "-o", "rss=", "-p", str(pid)], capture_output=True,
                text=True, timeout=2,
            )
            if result.returncode == 0 and result.stdout.strip():
                samples.append(int(result.stdout.strip()) / 1024)
        except (ValueError, subprocess.TimeoutExpired):
            pass
        stop.wait(0.01)


def trial(executable, count, expected):
    start = time.perf_counter()
    samples = []
    stop = threading.Event()
    with subprocess.Popen(
        [executable, str(count)], cwd=ROOT, env=ENV,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
    ) as process:
        sampler = threading.Thread(target=sample_rss, args=(process.pid, stop, samples), daemon=True)
        sampler.start()
        try:
            out, err = process.communicate(timeout=90)
        except subprocess.TimeoutExpired:
            process.kill()
            process.communicate()
            raise
        finally:
            stop.set()
            sampler.join()
    elapsed_ms = (time.perf_counter() - start) * 1000
    assert process.returncode == 0 and "READY" in out, (executable, out, err)
    row = next(line.split() for line in out.splitlines() if line.startswith("BENCH "))
    updates, checksum, loop_ms = map(int, row[1:])
    assert updates == count and checksum == expected, (count, expected, row)
    return loop_ms, elapsed_ms, max(samples, default=0)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--updates", type=int, default=1000)
    parser.add_argument("--repetitions", type=int, default=3)
    parser.add_argument("compilers", nargs="*", default=["./tjc", "./tjc-stage2-rebuilt"])
    args = parser.parse_args()

    if not 1 <= args.updates <= 100000 or not 1 <= args.repetitions <= 10:
        parser.error("invalid benchmark bounds")
    if platform.system() == "Linux" and os.environ.get("TJ_GUI_BENCH_DISPLAY") != "1":
        os.environ["TJ_GUI_BENCH_DISPLAY"] = "1"
        os.execvp("xvfb-run", ["xvfb-run", "-a", "-s", "-screen 0 800x600x24 -noreset",
                               sys.executable, __file__, *sys.argv[1:]])

    expected = sum(i % 101 for i in range(args.updates))
    with tempfile.TemporaryDirectory(prefix="tj-gui-bench-") as tmp:
        executable = Path(tmp) / "native-gui"
        for compiler in args.compilers:
            subprocess.run(
                [compiler, "build", "examples/native_gui_bench.tj", "-O3", "-o", executable],
                cwd=ROOT, env=ENV, check=True, timeout=300, stdout=subprocess.DEVNULL,
            )
            loops, resident = [], []
            for rep in range(args.repetitions):
                loop_ms, wall_ms, rss = trial(executable, args.updates, expected)
                loops.append(loop_ms)
                resident.append(rss)
                print(f"{compiler} run {rep + 1}: {args.updates} verified updates, "
                      f"{loop_ms} ms API loop, {wall_ms:.1f} ms total, "
                      f"sampled RSS {rss:.2f} MiB, executable {executable.stat().st_size} bytes",
                      flush=True)
            print(f"{compiler}: median API loop {statistics.median(loops)} ms, "
                  f"median RSS {statistics.median(resident):.2f} MiB", flush=True)

    print("Native GUI API benchmark: PASS")


if __name__ == "__main__":
    main()
