#!/usr/bin/env python3
"""Qualify half-open integer ranges against Stage 0 and rebuilt Stage 2.

All TJ fixtures live in temporary directories so the strict corpus is unchanged.
"""
import argparse
import os
from pathlib import Path
import re
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
MODES = {
    "reference": {"TJ_COMPILER_ASCII_LEXER": "0", "TJ_COMPILER_PACKED_LEX": "0"},
    "ASCII": {"TJ_COMPILER_ASCII_LEXER": "1", "TJ_COMPILER_PACKED_LEX": "0"},
    "packed": {"TJ_COMPILER_ASCII_LEXER": "1", "TJ_COMPILER_PACKED_LEX": "1",
               "TJ_COMPILER_PACKED_TOKENS": "1", "TJ_COMPILER_FRONTEND_TRACE": "1"},
}
BASE = dict({k: v for k, v in os.environ.items()
             if not k.startswith("TJ_") or k in ("TJ_CACHE_DIR", "TJ_BUILD_SCRIPTS_ROOT")},
            TJ_PATH=str(ROOT), TJ_COMPILER_BACKEND="strict", TJ_COMPILER_WORKERS="1",
            TJ_COMPILER_FINAL_TRACE="1", TJ_COMPILER_FRONTEND_SCAN="1",
            TJ_COMPILER_TEMPLATE_PREFLIGHT="1", TJ_COMPILER_PACKED_TOKENS="0")
CRASH = re.compile(r"panic:|goroutine \d|segmentation|sigsegv|traceback|stack overflow|fatal error", re.I)

PLAIN = '''struct Bound:
    b: int
    d: int

fn bound(label: string, value: int) -> int:
    println(label, value)
    return value

fn aliasBounds(a: int64, b: int64) -> int:
    var total = 0
    for i in a..b:
        total += i
    return total

fn early() -> int:
    for i in 0..5:
        try:
            if i == 2:
                return i
        finally:
            println("return cleanup", i)
    return -1

fn main():
    var total = 0
    for i in 0..10:
        total += i
    for i in 0 .. 10:
        total += i
    let n = 3
    for i in 1..n:
        total += i
    let a = Bound{b: 2, d: 0}
    let c = Bound{b: 0, d: 5}
    for i in a.b..c.d:
        total += i
    if 1.25 + 1e2 != 101.25:
        exit(1)
    println("lex", total, aliasBounds(-2, 2))
    var count = 0
    for i in bound("start", 1)..bound("end", 4):
        count += 1
    for i in bound("empty start", 3)..bound("empty end", 3):
        exit(2)
    for i in bound("inverted start", 8)..bound("inverted end", 2):
        exit(3)
    println("count", count)
    let i = 5
    total = 0
    for i in 0..i:
        total += i
    for i in 0..2:
        total += i
    println("shadow", total, i)
    total = 0
    for i in 0..4:
        for i in 0..i:
            total += i
    println("nested", total, i)
    var end = 4
    total = 0
    for i in 0..end:
        total += i
        end = 1
    println("saved", total, end)
    total = 0
    let low = 1
    let high = 3
    for i in low + 1..high * 2:
        total += i
    let items = []int{10, 20, 30}
    for i in 0..len(items):
        total += items[i]
    println("precedence", total)
    total = 0
    for i in 0..8:
        if i == 2:
            continue
        if i == 6:
            break
        total += i
    println("control", total)
    total = 0
    for i in 0..6:
        try:
            if i == 1:
                continue
            if i == 4:
                break
            total += i
        finally:
            total += 10
    println("finally", total)
    total = 0
    for i in 0..3:
        try:
            if i == 1:
                throw Error("Failure", "caught")
            total += i
        catch err:
            total += 20
            continue
        finally:
            total += 100
    println("catch", total)
    println("early", early())
    let lo = -9223372036854775807 - 1
    let hi = 9223372036854775807
    for i in hi - 2..hi:
        println("high", i)
    for i in lo..lo + 2:
        println("low", i)
    for i in hi..hi:
        exit(4)
    for i in hi..lo:
        exit(5)
    total = 0
    for i in []int{
        2,
}[0]..{
  0: 5,
}[0]:
        total += i
    println("multiline", total)
'''
PLAIN_EXPECTED = """lex 102 -2
start 1
end 4
empty start 3
empty end 3
inverted start 8
inverted end 2
count 3
shadow 11 5
nested 4 5
saved 6 1
precedence 74
control 13
finally 55
catch 322
return cleanup 0
return cleanup 1
return cleanup 2
early 2
high 9223372036854775805
high 9223372036854775806
low -9223372036854775808
low -9223372036854775807
multiline 9
"""

COMPOSED = '''enum State:
    Active(value: int)
    Idle

trait Looping:
    fn total(self, n: int) -> int:
        var count = self.offset
        for i in 0..n:
            match State.Active(i):
                Active(value):
                    count += value
                Idle:
                    count += 1000
        return count

class First with Looping:
    offset: int
    fn init(self, value: int):
        self.offset = value

class Second with Looping:
    offset: int
    fn init(self, value: int):
        self.offset = value

fn last[T](values: []T) -> T:
    var value = values[0]
    for i in 1..len(values):
        value = values[i]
    return value

fn identity[T](value: T) -> T:
    return value

fn addDefault(value: int, amount: int = 1) -> int:
    return value + amount

fn one(value: int, fail: int) -> Result[int,string]:
    if value == fail:
        return Result[int,string].Err("stopped")
    return Result[int,string].Ok(value)

fn propagated(fail: int) -> Result[int,string]:
    var total = 0
    for i in 0..4:
        let x = one(i, fail)?
        total += x
    return Result[int,string].Ok(total)

fn show(result: Result[int,string]):
    match result:
        Ok(value):
            println("ok", value)
        Err(error):
            println("err", error)

fn main():
    fn local(n: int = 3) -> int:
        return n
    var total = 0
    for i in addDefault(-1)..local():
        total += identity[int](addDefault(i))
    println("helpers", total)
    println("generic", last[int]([]int{1, 2, 3}), last[string]([]string{"a", "b"}))
    println("traits", First(10).total(4), Second(20).total(3))
    show(propagated(-1))
    show(propagated(2))
'''
COMPOSED_EXPECTED = """helpers 6
generic 3 b
traits 16 23
ok 6
err stopped
"""

SCALAR = '''fn rangeScalar(end: int) -> int:
    var count = 0
    for i in 100000..end:
        count += i % 2
    return count
fn main():
    let end = parseInt(args()[0])
    if rangeScalar(end) != (end - 100000) / 2:
        exit(1)
    println("scalar PASS")
'''

BODY = "\n        println(i)\n"
DELIMITER = "'..' is only valid between two bounds in a for-in header"
START = "range start bound must be int or int64"
END = "range end bound must be int or int64"
NEGATIVE = [
    ("for i in 1.0..2.0:" + BODY, ("TJ:4:10: " + START,)),
    ("for i in 1e2..1e3:" + BODY, (START,)),
    ("for i in 0..1.5:" + BODY, ("TJ:4:13: " + END,)),
    ("for i in 0..1e3:" + BODY, (END,)),
    ('for i in "text"..1:' + BODY, (START,)),
    ('for i in 0.."text":' + BODY, (END,)),
    ("for i in true..3:" + BODY, (START,)),
    ("for i in 0..false:" + BODY, (END,)),
    ("let x: any = 2\n    for i in x..3:" + BODY, (START,)),
    ("let x: any = 2\n    for i in 0..x:" + BODY, (END,)),
    ("for i in []int{1}..2:" + BODY, (START,)),
    ("for i in 0..{1: 2}:" + BODY, (END,)),
    ("for i in 0..2:\n        i = 0\n", ("cannot assign to immutable binding i",)),
    ("for i in 0..2:\n        i += 1\n", ("cannot assign to immutable binding i",)),
    ("for i in 0..2:" + BODY + "    println(i)\n", ("undefined variable 'i'",)),
    ("for i in 1..=5:" + BODY, ("expected expression",)),
    ("for i in 0...5:" + BODY, ("expected expression",)),
    ("for i in ..5:" + BODY, (DELIMITER,)),
    ("for i in 0..:" + BODY, ("expected expression",)),
    ("for i in 0..5..1:" + BODY, (DELIMITER,)),
    ("for a, b in 0..5:\n        println(a)\n", ("for-in loop requires one binding",)),
    ("for i in 0:" + BODY, ("iteration requires a map or sequence",)),
    ("let r = 0..5\n", (DELIMITER,)),
    ("foo(0..5)\n", (DELIMITER,)),
]


def run(command, env, diagnostic=None):
    result = subprocess.run(command, cwd=ROOT, env=env, text=True,
                            capture_output=True, timeout=240)
    if diagnostic is None:
        ok = result.returncode == 0
    else:
        ok = (result.returncode == 1 and result.stderr
              and any(want in result.stderr for want in diagnostic)
              and "__tj_local_" not in result.stderr
              and not CRASH.search(result.stderr))
    if not ok:
        raise RuntimeError(f"{command!r}: exit {result.returncode}, want {diagnostic!r}\n"
                           f"{result.stdout}{result.stderr}")
    return result


def emit(compiler, path, ir, env, direct_packed=False):
    result = run([compiler, "emit-ir", path, "-O3", "-o", ir], env)
    if "text_imports=0 legacy_escape=0" not in result.stderr:
        raise RuntimeError(f"missing strict retained-path evidence\n{result.stderr}")
    if direct_packed and f"direct packed lexer module={path}" not in result.stderr:
        raise RuntimeError(f"fixture did not reach direct packed lexer\n{result.stderr}")
    return ir.read_bytes()


def inspect_scalar(ir):
    body = re.search(r"^define i64 @tj_fn_rangeScalar\(.*?^}", ir.decode(), re.M | re.S)
    if not body:
        raise RuntimeError("missing typed scalar function")
    code = body.group()
    calls = set(re.findall(r"\bcall\b[^@\n]*@([\w.]+)\(", code))
    allowed = {"tj_gc_enter", "tj_gc_leave", "tj_gc_poll", "tj_gc_poll_loop"}
    if calls - allowed or "icmp slt i64" not in code or not re.search(r"add i64 .*?, 1\b", code):
        raise RuntimeError(f"non-scalar or allocating range lowering: {calls - allowed}\n{code}")


def check_allocations(exe, env):
    results = {}
    for gc in ("full", "generational"):
        rows = []
        for end in ("100000", "200000", "400000"):
            result = run([exe, end], dict(env, TJ_GC_MODE=gc, TJ_RUNTIME_PROFILE="1"))
            if result.stdout != "scalar PASS\n":
                raise RuntimeError(result.stdout)
            match = re.search(r"TJ GC allocations: requests=(\d+) requested_payload_bytes=(\d+)",
                              result.stderr)
            if not match:
                raise RuntimeError(f"missing allocation profile\n{result.stderr}")
            rows.append(tuple(map(int, match.groups())))
        if len(set(rows)) != 1:
            raise RuntimeError(f"{gc}: range-induced allocations: {rows}")
        results[gc] = rows[0]
    return results


def qualify(compilers, tmp):
    fixtures = {}
    for name, source in (("plain", PLAIN), ("composed", COMPOSED), ("scalar", SCALAR)):
        path = tmp / (name + ".tj")
        path.write_text(source)
        fixtures[name] = path
    invalid = tmp / "invalid.tj"
    ir = tmp / "range.ll"
    exe = tmp / "range-program"
    for stage, compiler in zip(("Stage 0", "rebuilt Stage 2"), compilers):
        previous = {}
        modes = {"Go": {}} if stage == "Stage 0" else MODES
        for mode, flags in modes.items():
            env = dict(BASE, **flags)
            for name, expected in (("plain", PLAIN_EXPECTED), ("composed", COMPOSED_EXPECTED),
                                   ("scalar", None)):
                path = fixtures[name]
                emitted = emit(compiler, path, ir, env, mode == "packed" and name != "composed")
                if name in previous and emitted != previous[name]:
                    raise RuntimeError(f"{stage}: {mode} emitted different IR for {name}")
                previous[name] = emitted
                if name == "scalar":
                    inspect_scalar(emitted)
                run([compiler, "build", path, "-O3", "-o", exe], env)
                if name == "scalar":
                    counts = check_allocations(exe, env)
                    print(f"{stage} {mode}: scalar allocation totals {counts}, zero range delta",
                          flush=True)
                else:
                    for gc in ("full", "generational"):
                        got = run([exe], dict(env, TJ_GC_MODE=gc, TJ_GC_STRESS_EVERY="1")).stdout
                        if got != expected:
                            raise RuntimeError(f"{stage} {mode} {name} {gc}:\n{got!r}\nwant {expected!r}")
            for body, diagnostic in NEGATIVE:
                invalid.write_text("fn foo(x: int):\n    println(x)\nfn main():\n    " + body)
                run([compiler, "check", invalid], env, diagnostic)
            print(f"{stage} {mode}: strict IR, both GC modes, {len(NEGATIVE)} diagnostics PASS",
                  flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("compilers", nargs=2, type=Path, metavar="COMPILER",
                        help="Stage 0 followed by rebuilt Stage 2")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="tj-range-loops-") as directory:
        qualify([compiler.resolve(strict=True) for compiler in args.compilers], Path(directory))


if __name__ == "__main__":
    main()
