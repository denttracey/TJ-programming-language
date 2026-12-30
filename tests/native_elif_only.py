#!/usr/bin/env python3
"""Qualify the canonical chained-conditional spelling on both compilers."""
import argparse
import os
from pathlib import Path
import re
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
BASE = dict({k: v for k, v in os.environ.items()
             if not k.startswith("TJ_") or k in ("TJ_CACHE_DIR", "TJ_BUILD_SCRIPTS_ROOT")},
            TJ_PATH=str(ROOT), TJ_COMPILER_BACKEND="strict", TJ_COMPILER_WORKERS="1",
            TJ_COMPILER_FINAL_TRACE="1", TJ_COMPILER_FRONTEND_SCAN="1",
            TJ_COMPILER_TEMPLATE_PREFLIGHT="1", TJ_COMPILER_PACKED_TOKENS="0")
MODES = {
    "reference": {"TJ_COMPILER_ASCII_LEXER": "0", "TJ_COMPILER_PACKED_LEX": "0"},
    "ASCII": {"TJ_COMPILER_ASCII_LEXER": "1", "TJ_COMPILER_PACKED_LEX": "0"},
    "packed": {"TJ_COMPILER_ASCII_LEXER": "1", "TJ_COMPILER_PACKED_LEX": "1",
               "TJ_COMPILER_PACKED_TOKENS": "1", "TJ_COMPILER_FRONTEND_TRACE": "1"},
}

PLAIN = '''fn probe(n: int) -> bool:
    println("probe", n)
    return n == 2

fn main():
    if probe(1):
        println("wrong")
    elif probe(2):
        println("chosen")
    elif probe(3):
        println("wrong")
    else:
        println("wrong")
    if false:
        println("wrong")
    elif true:
        println("no else")
    if false:
        println("wrong")
    else:
        if true:
            println("nested")
        elif true:
            println("wrong")
    if {
        1: 2,
    }[1] == 2:
        println("multiline")
    for i in 0..3:
        if i == 0:
            println("zero")
        elif i == 1:
            continue
        else:
            println("two")
    # else if is only text here
    println("else if", `else if`)
'''
PLAIN_EXPECTED = """probe 1
probe 2
chosen
no else
nested
multiline
zero
two
else if else if
"""

COMPOSED = '''enum State:
    Ready(n: int)
    Closed

class Counter:
    fn choose(self, n: int) -> string:
        if n == 0:
            return "zero"
        elif n == 1:
            return "one"
        else:
            return "other"

fn identity[T](value: T, yes: bool) -> T:
    if false:
        return value
    elif yes:
        return value
    else:
        return value

fn main():
    let c = Counter()
    match State.Ready(1):
        Ready(n):
            if n < 0:
                println("wrong")
            elif n == 1:
                println(c.choose(n), identity[int](42, true))
            else:
                println("wrong")
        Closed:
            println("wrong")
'''
NEGATIVES = [
    ("    if false:\n        println(0)\n    else if true:\n        println(1)\n", 4),
    ("    if false:\n        println(0)\n    else   if true:\n        println(1)\n", 4),
    ("    if false:\n        println(0)\n    else\tif true:\n        println(1)\n", 4),
    ("    if true:\n        if false:\n            println(0)\n        else if true:\n            println(1)\n    else:\n        println(2)\n", 5),
    ("    if false:\n        println(0)\n    elif false:\n        println(1)\n    else if true:\n        println(2)\n", 6),
    ("    for i in 0..2:\n        if i == 0:\n            println(0)\n        else if i == 1:\n            println(1)\n", 5),
    ("    if false:\n        println(0)\n    else:\n        if true:\n            println(1)\n        else if false:\n            println(2)\n", 7),
]
MESSAGE = "'else if' is unsupported; use 'elif'"
CRASH = re.compile(r"panic:|goroutine \d|segmentation|sigsegv|traceback|stack overflow|fatal error|__tj_local_", re.I)


def run(args, env):
    return subprocess.run([str(x) for x in args], cwd=ROOT, env=env,
                          text=True, capture_output=True, timeout=180)


def require(result):
    if result.returncode or CRASH.search(result.stderr):
        raise RuntimeError(f"{result.args}: {result.returncode}\n{result.stdout}\n{result.stderr}")
    return result


def direct(result, path, mode):
    if mode == "packed" and f"direct packed lexer module={path}" not in result.stderr:
        raise RuntimeError(f"fixture did not reach direct packed lexer:\n{result.stderr}")


def qualify(compilers, tmp):
    plain = tmp / "plain.tj"
    composed = tmp / "composed.tj"
    negative = tmp / "negative.tj"
    plain.write_text(PLAIN)
    composed.write_text(COMPOSED)
    ir = tmp / "elif.ll"
    exe = tmp / "elif-test"
    for stage, compiler in zip(("Stage 0", "rebuilt Stage 2"), compilers):
        previous = {}
        modes = {"Go": {}} if stage == "Stage 0" else MODES
        for mode, flags in modes.items():
            env = dict(BASE, **flags)
            for path, expected in ((plain, PLAIN_EXPECTED), (composed, "one 42\n")):
                result = require(run([compiler, "emit-ir", path, "-O3", "-o", ir], env))
                if "text_imports=0 legacy_escape=0" not in result.stderr:
                    raise RuntimeError("missing strict retained-path evidence")
                if path == plain:
                    direct(result, path, mode)
                current = ir.read_bytes()
                if path in previous and previous[path] != current:
                    raise RuntimeError(f"{stage} {mode}: differing IR for {path.name}")
                previous[path] = current
                require(run([compiler, "build", path, "-O3", "-o", exe], env))
                for gc in ("full", "generational"):
                    got = require(run([exe], dict(env, TJ_GC_MODE=gc, TJ_GC_STRESS_EVERY="1")))
                    if got.stdout != expected:
                        raise RuntimeError(f"{stage} {mode} {gc}: {got.stdout!r}, want {expected!r}")
            for body, line in NEGATIVES:
                negative.write_text("fn main():\n" + body)
                result = run([compiler, "check", negative], env)
                expected = f"TJ:{line}:1: {MESSAGE}"
                if (result.returncode != 1 or CRASH.search(result.stderr)
                        or not any(s in (expected, "parser error: " + expected, str(negative) + ": " + expected)
                                   for s in result.stderr.splitlines())):
                    raise RuntimeError(f"{stage} {mode}: want {expected!r}, got {result.returncode}\n{result.stderr}")
                direct(result, negative, mode)
            print(f"{stage} {mode}: strict IR, both GC modes, {len(NEGATIVES)} exact diagnostics PASS", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("compilers", nargs=2, type=Path, metavar="COMPILER",
                        help="Stage 0 followed by rebuilt Stage 2")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="tj-elif-only-") as directory:
        qualify([compiler.resolve(strict=True) for compiler in args.compilers], Path(directory))


if __name__ == "__main__":
    main()
