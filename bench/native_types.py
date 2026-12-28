#!/usr/bin/env python3
"""Compare the same native TJ workload with typed lowering on and off."""
import statistics
import subprocess
import sys
import time


def measure(path: str, repeats: int = 7) -> tuple[float, str]:
    # Warm up the executable and its filesystem pages before collecting samples.
    expected = subprocess.run([path], check=True, capture_output=True, text=True).stdout.strip()
    samples = []
    for _ in range(repeats):
        start = time.perf_counter()
        result = subprocess.run([path], check=True, capture_output=True, text=True)
        samples.append(time.perf_counter() - start)
        output = result.stdout.strip()
        if output != expected:
            raise SystemExit(f"{path}: inconsistent output {output!r} != {expected!r}")
    return statistics.median(samples), expected


boxed, boxed_output = measure("/tmp/tj-boxed-bench")
typed, typed_output = measure("/tmp/tj-typed-bench")
if boxed_output != typed_output:
    raise SystemExit(f"outputs differ: boxed={boxed_output!r}, typed={typed_output!r}")
print(f"result: {typed_output}")
print(f"boxed median: {boxed:.6f} s")
print(f"typed median: {typed:.6f} s")
print(f"speedup: {boxed / typed:.2f}x")
