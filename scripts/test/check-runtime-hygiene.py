#!/usr/bin/env python3
"""Check C runtime compiler diagnostics and the source fragment column limit."""
import os
from pathlib import Path
import shlex
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
OPTIONAL_WARNINGS = ("-Wlogical-op", "-Wmisleading-indentation")
CLANG_ERRORS = ("-Werror=unused-parameter", "-Werror=misleading-indentation")
COLUMN_LIMIT = 100


def compile_runtime(cc):
    version = subprocess.run([*cc, "--version"], capture_output=True, text=True, check=True)
    clang = "clang" in version.stdout.lower()
    optional = (*OPTIONAL_WARNINGS, *CLANG_ERRORS) if clang else OPTIONAL_WARNINGS
    flags = ["-std=gnu11", "-O1", "-Wall", "-Wextra"]
    for flag in optional:
        probe = subprocess.run(
            [*cc, "-Werror", flag, "-x", "c", "-fsyntax-only", "-"],
            input="int probe;\n", capture_output=True, text=True,
        )
        if probe.returncode == 0:
            flags.append(flag)
    if not clang:
        flags.append("-Werror")
    result = subprocess.run(
        [*cc, *flags, "-c", str(ROOT / "runtime/tj_runtime.c"), "-o", os.devnull],
        capture_output=True, text=True,
    )
    if result.stderr:
        print(result.stderr, end="", file=sys.stderr)
    return result.returncode


def main():
    cc = shlex.split(os.environ.get("CC", "cc"))
    if not cc:
        print("CC must name a C compiler", file=sys.stderr)
        return 1
    try:
        compile_status = compile_runtime(cc)
    except (OSError, subprocess.CalledProcessError) as err:
        print(f"Cannot run {shlex.join(cc)}: {err}", file=sys.stderr)
        return 1
    wide = []
    for path in sorted((ROOT / "runtime/source").glob("*.inc")):
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if len(line) > COLUMN_LIMIT:
                wide.append(f"{path.relative_to(ROOT)}:{number} is {len(line)} columns")
    if wide:
        print(f"Runtime source exceeds {COLUMN_LIMIT} columns", *wide, sep="\n  ", file=sys.stderr)
    if compile_status or wide:
        return 1
    print(f"Runtime hygiene: {shlex.join(cc)} and source widths passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
