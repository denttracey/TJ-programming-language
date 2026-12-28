#!/usr/bin/env python3
"""Compare small-file archive creation across two built Archive Managers."""

import argparse
import json
import statistics
import subprocess
import tarfile
import tempfile
import time
import zipfile
from pathlib import Path


def sample(exe, work, sources, suffix, expected):
    start = time.perf_counter()
    path = Path(subprocess.run(
        [exe, "--test-create", work, "small", suffix, *sources],
        check=True, capture_output=True, text=True, timeout=120,
    ).stdout.strip())
    elapsed = (time.perf_counter() - start) * 1000
    if suffix == ".zip":
        with zipfile.ZipFile(path) as archive:
            actual = {name: archive.read(name) for name in archive.namelist()}
    else:
        with tarfile.open(path) as archive:
            actual = {item.name: archive.extractfile(item).read() for item in archive if item.isfile()}
    if actual != expected:
        raise RuntimeError(f"{exe} produced different archive contents for {suffix}")
    path.unlink()
    return elapsed


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("updated", type=Path)
    parser.add_argument("--trials", type=int, default=5)
    parser.add_argument("--json", type=Path)
    args = parser.parse_args()
    if args.trials < 1:
        parser.error("at least one measured trial is required")
    executables = {"baseline": args.baseline.resolve(), "updated": args.updated.resolve()}
    result = {}
    with tempfile.TemporaryDirectory(prefix="tj-archive-bench-") as directory:
        work = Path(directory)
        expected = {f"file-{i:02}.txt": (f"sample {i:02} data\n" * 32).encode()
                    for i in range(12)}
        sources = [work / name for name in expected]
        for source in sources:
            source.write_bytes(expected[source.name])
        for suffix in (".zip", ".tar", ".tar.gz", ".tar.bz2", ".tar.xz"):
            trials = {key: [] for key in executables}
            for exe in executables.values():
                sample(exe, work, sources, suffix, expected)
            for trial in range(args.trials):
                labels = list(executables)
                if trial % 2:
                    labels.reverse()
                for label in labels:
                    trials[label].append(sample(executables[label], work, sources, suffix, expected))
            medians = {key: statistics.median(values) for key, values in trials.items()}
            result[suffix] = {"trials_ms": trials, "median_ms": medians}
            print(f"{suffix}: {medians['baseline']:.2f} ms baseline, "
                  f"{medians['updated']:.2f} ms updated and contents verified", flush=True)
    if args.json:
        args.json.write_text(json.dumps(result, indent=2) + "\n")


if __name__ == "__main__":
    main()
