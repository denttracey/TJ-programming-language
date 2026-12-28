#!/usr/bin/env python3
"""Compare real native library fixtures in two TJ source trees."""
import argparse
import gzip
import hashlib
import json
import os
from pathlib import Path
import platform
import statistics
import subprocess
import tempfile
import time


FIXTURES = {
    "yaml": "examples/yaml_test.tj",
    "json-web": "examples/web_mvt_test.tj",
    "sqlite": "examples/sqlite_session_test.tj",
    "regex-crypto": "tests/standard_libraries_test.tj",
}


def run(args, root, environment):
    return subprocess.run(args, cwd=root, env=environment, capture_output=True,
                          check=True, timeout=180).stdout


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path, help="built compiler in the baseline source tree")
    parser.add_argument("updated", type=Path, help="built compiler in the updated source tree")
    parser.add_argument("--json", type=Path)
    args = parser.parse_args()
    compilers = {"baseline": args.baseline.resolve(strict=True),
                 "updated": args.updated.resolve(strict=True)}
    environments = {
        label: dict(os.environ, TJ_PATH=str(compiler.parent), TJ_GC_MODE="generational",
                    TJ_GC_NURSERY_BYTES="33554432", TJ_GC_STRESS_EVERY="0",
                    TJ_COMPILER_WORKERS="1")
        for label, compiler in compilers.items()
    }
    result = {"platform": platform.platform(), "profile": "-O3",
              "workloads": {}, "compiler_sha256": {
                  label: hashlib.sha256(path.read_bytes()).hexdigest()
                  for label, path in compilers.items()
              }}
    with tempfile.TemporaryDirectory(prefix="tj-library-bench-") as scratch:
        work = Path(scratch)
        payload = (b"TJ benchmark payload, with repeated text and bytes\n" * 256
                   + bytes(range(256)) * 4)
        data = work / "payload"
        data.write_bytes(payload)
        builds = {}
        for label, compiler in compilers.items():
            for fixture, source in FIXTURES.items():
                exe = work / (label + "-" + fixture)
                run([compiler, "build", source, "-O3", "-o", exe],
                    compiler.parent, environments[label])
                builds[label, fixture] = exe

        for workload in (*FIXTURES, "gzip"):
            trials = {label: [] for label in compilers}
            for trial in range(-1, 5):
                labels = tuple(compilers)
                if trial % 2:
                    labels = labels[::-1]
                for label in labels:
                    root = compilers[label].parent
                    exe = builds[label, "regex-crypto" if workload == "gzip" else workload]
                    output = work / "output"
                    output.unlink(missing_ok=True)
                    command, expected = {
                        "yaml": ([exe], b"YAML PASS"),
                        "json-web": ([exe], b"MVT PASS"),
                        "sqlite": ([exe, output], b"SQLite SQL workspace: PASS"),
                        "regex-crypto": ([exe, "vectors"], b"Native crypto and regex vectors: PASS"),
                        "gzip": ([exe, "encode", "gzip", data, output], b""),
                    }[workload]
                    start = time.perf_counter()
                    stdout = run(command, root, environments[label])
                    elapsed = (time.perf_counter() - start) * 1000
                    if stdout.strip() != expected:
                        raise RuntimeError(f"Fixture failed for {label} {workload}: {stdout!r}")
                    if workload == "gzip" and gzip.decompress(output.read_bytes()) != payload:
                        raise RuntimeError(f"{label} gzip content did not match")
                    if trial >= 0:
                        trials[label].append(elapsed)
            medians = {label: statistics.median(values) for label, values in trials.items()}
            result["workloads"][workload] = {"median_ms": medians, "trials_ms": trials}
            print(f"{workload}: {medians['baseline']:.2f} ms baseline, "
                  f"{medians['updated']:.2f} ms updated", flush=True)
    if args.json:
        args.json.write_text(json.dumps(result, indent=2) + "\n")


if __name__ == "__main__":
    main()
