#!/usr/bin/env python3
"""Bitwise lexer/parser/checker parity."""
import argparse
import re
import tempfile
from pathlib import Path

from native_elif_only import BASE, MODES, CRASH, direct, require, run

PLAIN = '''struct Flags:
    value: int64
fn main():
    var n: int64 = 7
    let m: int = ~n
    n&=m
    n|=2
    n^=4
    n<<=1
    n>>=3
    let xs = []int{1}
    xs[0] ^= 7
    let mapping = {"k": 1}
    mapping["k"] <<= 2
    let s = Flags{value: 3}
    s.value |= 8
    for var i = 1; i < 10; i <<= 1:
        println(i)
    let precedence: int = ~n*m + n<<2 | n^m&7
    let comparison: bool = ((n & m) == 0) || !false && true
    let shifts: int = 1<<2>>3
    let pendingChecks: int = (1 << -1) | (1 >> 64)
    # |= <<= & ^ ~ are literal text here
    println("<<= | ^ ~", `>>= & ~`, precedence, comparison, shifts, pendingChecks)
'''
COMPOSED = '''interface L:
    fn left(self) -> int
interface R:
    fn right(self) -> int
class Both implements L, R:
    fn left(self) -> int:
        return 1
    fn right(self) -> int:
        return 2
fn mask[T: L & R](value: T) -> int:
    return value.left() | value.right()
fn identity[T](value: T) -> T:
    return value
fn defaultMask(n: int = 4) -> int:
    return n
fn main():
    let n: int64 = 7
    let x: int = identity(n & 3)
    let y: int = mask[Both](Both())
    println(x, y, defaultMask() << 1)
'''
NEGATIVES = [
    ("let x = 1 & 1.0", "operator & requires int or int64 operands"),
    ("let x = true | 1", "operator | requires int or int64 operands"),
    ('let x = 1 ^ "s"', "operator ^ requires int or int64 operands"),
    ("let x = 1 << true", "operator << requires int or int64 operands"),
    ("let x = 1.0 >> 1", "operator >> requires int or int64 operands"),
    ("let x = ~1.0", "operator ~ requires int or int64 operand"),
    ("let x = ~false", "operator ~ requires int or int64 operand"),
    ("let v: any = 1\n    let x = v & 1", "operator & requires int or int64 operands"),
    ("let x = []int{1} & 1", "operator & requires int or int64 operands"),
    ('let x = {"a": 1} | 2', "operator | requires int or int64 operands"),
    ("let x = (1&false) + 1", "operator & requires int or int64 operands"),
    ("let x = 1 | 2 == 3", "operator | requires int or int64 operands"),
    ("let x = 1 ^ 2 < 3", "operator ^ requires int or int64 operands"),
    ("var n = 1.0\n    n ^= 2", "operator ^= requires int or int64 operands"),
    ("var n = 1\n    n <<= false", "operator <<= requires int or int64 operands"),
    ("let n = 1\n    n &= 2", "cannot assign to immutable binding n"),
    ("let xs = []float64{1.0}\n    xs[0] |= 1", "operator |= requires int or int64 operands"),
    ('let m = {"k": true}\n    m["k"] >>= 1', "operator >>= requires int or int64 operands"),
    ("var n = 1\n    let f = lambda[int]():\n        n <<= 1\n        return n", "cannot rebind a snapshot capture"),
    ("let x = 1 <<", ""),
    ("let x = 1 <<< 2", ""),
    ("let x = 1 & & 2", ""),
    ("let x = 1 >>> 2", ""),
    ("let x = ~", ""),
    ("let x = 1 >>= 2", ""),
]


def reject(result, message):
    assert result.returncode == 1 and message in result.stderr and not CRASH.search(result.stderr), (
        result.args, result.returncode, result.stdout, result.stderr, message)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("compilers", nargs=2, type=Path, metavar="COMPILER")
    args = parser.parse_args()
    compilers = [c.resolve(strict=True) for c in args.compilers]
    with tempfile.TemporaryDirectory(prefix="tj-bitwise-frontend-") as directory:
        src = Path(directory) / "source.tj"
        coordinates = {}
        for stage, compiler in zip(("Stage 0", "rebuilt Stage 2"), compilers):
            modes = {"Go": {}} if stage == "Stage 0" else MODES
            for mode, flags in modes.items():
                env = dict(BASE, **flags)
                for source in (PLAIN, COMPOSED):
                    src.write_text(source)
                    result = require(run([compiler, "check", src], env))
                    if source == PLAIN:
                        direct(result, src, mode)
                for body, message in NEGATIVES:
                    src.write_text("fn main():\n    " + body + "\n")
                    result = run([compiler, "check", src], env)
                    reject(result, message)
                    if "lambda[" not in body:
                        direct(result, src, mode)
                    if message.startswith("operator "):
                        match = re.search(r"TJ:(\d+:\d+): " + re.escape(message), result.stderr)
                        assert match, (mode, body, result.stderr)
                        if body in coordinates:
                            assert coordinates[body] == match[1], (mode, body, result.stderr, coordinates[body])
                        coordinates[body] = match[1]
                print(f"{stage} {mode}: 2 positive fixtures, {len(NEGATIVES)} negatives PASS", flush=True)



if __name__ == "__main__":
    main()
