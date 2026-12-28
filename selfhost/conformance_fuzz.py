#!/usr/bin/env python3
"""Deterministic Stage 0/Stage 2 differential smoke corpus."""
from pathlib import Path
import itertools
import argparse
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
STAGE0 = ROOT / "tjc"
STAGE2 = ROOT / "tjc-stage2"


def invoke(compiler: Path, command: str, source: Path):
    return subprocess.run(
        [str(compiler), command, str(source)],
        cwd=ROOT,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
    )


def assert_same(label, left, right):
    if (left.returncode, left.stdout, left.stderr) != (
        right.returncode, right.stdout, right.stderr
    ):
        raise SystemExit(
            f"{label}: Stage 0/Stage 2 mismatch\n"
            f"stage0 status={left.returncode} stdout={left.stdout!r} stderr={left.stderr!r}\n"
            f"stage2 status={right.returncode} stdout={right.stdout!r} stderr={right.stderr!r}"
        )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--start", type=int, default=0)
    parser.add_argument("--stop", type=int, default=24)
    options = parser.parse_args()
    if not 0 <= options.start < options.stop <= 24:
        parser.error("expected 0 <= start < stop <= 24")
    if not STAGE0.exists() or not STAGE2.exists():
        raise SystemExit("build tjc and tjc-stage2 before running conformance_fuzz.py")

    with tempfile.TemporaryDirectory(prefix="tj-conformance-") as directory:
        temp = Path(directory)
        cases = []
        values = range(1, 10)
        operators = ("+", "-", "*", "%")
        index = 0
        for a, b, op in itertools.product(values, values, operators):
            # Keep generated outputs small while exploring a broad expression matrix.
            if op == "%" and b == 0:
                continue
            source = temp / f"valid_{index:03}.tj"
            source.write_text(
                "fn main():\n"
                f"    let value: int = {a} {op} {b}\n"
                "    println(value)\n",
                encoding="utf-8",
            )
            cases.append(source)
            index += 1
            if index >= 24:
                break

        for source in cases[options.start:options.stop]:
            label = source.name
            for command in ("tokens", "check", "run"):
                left = invoke(STAGE0, command, source)
                right = invoke(STAGE2, command, source)
                assert_same(f"{label} {command}", left, right)

        # Invalid programs must fail identically and route diagnostics to stderr.
        invalid_sources = {
            "bad_syntax.tj": "fn main():\n    let = 1\n",
            "bad_type.tj": 'fn main():\n    let value: int = "not an integer"\n',
            "bad_call.tj": "fn main():\n    println(missingFunction())\n",
            "bad_return.tj": "fn value() -> int:\n    return true\n",
        }
        for name, text in invalid_sources.items():
            source = temp / name
            source.write_text(text, encoding="utf-8")
            left = invoke(STAGE0, "check", source)
            right = invoke(STAGE2, "check", source)
            if left.returncode == 0 or right.returncode == 0:
                raise SystemExit(f"{name}: invalid source was accepted")
            if left.returncode != right.returncode:
                raise SystemExit(f"{name}: compiler exit statuses differ")
            if left.stdout or right.stdout or not left.stderr or not right.stderr:
                raise SystemExit(f"{name}: diagnostics are not consistently routed to stderr")

    print(f"Stage 0/Stage 2 generated conformance passed ({options.stop-options.start} valid programs, indices {options.start}..{options.stop-1}, + invalid cases)")


if __name__ == "__main__":
    main()
