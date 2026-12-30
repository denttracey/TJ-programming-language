#!/usr/bin/env python3
"""Qualify brace literals with both compilers and every self-hosted lexer."""

import argparse
import os
from pathlib import Path
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
MODES = {
    "reference": {"TJ_COMPILER_ASCII_LEXER": "0", "TJ_COMPILER_PACKED_LEX": "0"},
    "ASCII": {"TJ_COMPILER_ASCII_LEXER": "1", "TJ_COMPILER_PACKED_LEX": "0"},
    "packed": {
        "TJ_COMPILER_ASCII_LEXER": "1",
        "TJ_COMPILER_PACKED_LEX": "1",
        "TJ_COMPILER_PACKED_TOKENS": "1",
        "TJ_COMPILER_FRONTEND_TRACE": "1",
    },
}
SOURCE = '''enum State:
    Ready
    Closed

struct Foo:
    state: State
    numbers: map[int]int
    label: string

fn wrap(label: string, value: Foo) -> string:
    return label + value.label

fn main():
    let x = 42
    let noStrings = []string{
        # comment-only line and ignored brace: }

} # close at column zero
    let noEntries: map[int]int = {
    } # close at block indent
    let values = []Foo{
     Foo{
        state: State.Ready,
          numbers: {
       1: x,
         }, # close deeper than block indent
        label: f"{x}",
  },
    }
    println(wrap(f"{{{x}}} ", Foo{
        state: State.Closed,
        numbers: {},
        label: f"{x}",
    }))
    for value in []Foo{
      values[0],
            }: # body is indented from the for statement
        if Foo{
     state: State.Ready,
         numbers: {1: x,},
         label: "{", # }
        }.numbers[1] == x:
            println(value.label)
    match Foo{
        state: State.Ready,
        numbers: {},
        label: "}",
}.state:
        Ready:
            var total = 0
            while {
  1: x,
}[1] > total:
                total += x
            println(total, len(noStrings), len(noEntries))
        Closed:
            exit(1)
    println([]int{9,}[0], {1: 8,}[1])
'''
EXPECTED = "{42} 42\n42\n42 0 0\n9 8"


def run(command, env, diagnostic=None):
    result = subprocess.run(command, cwd=ROOT, env=env, text=True,
                            capture_output=True, timeout=240)
    success = result.returncode == 0
    if diagnostic is None:
        passed = success
    else:
        passed = result.returncode == 1 and bool(result.stderr) and diagnostic in result.stderr
    if not passed:
        raise RuntimeError(f"{command!r} exited {result.returncode}\n"
                           f"{result.stdout}{result.stderr}")
    return result


def qualify(compilers, tmp):
    env = dict(os.environ, TJ_PATH=str(ROOT), TJ_COMPILER_BACKEND="strict",
               TJ_COMPILER_FRONTEND_SCAN="1", TJ_COMPILER_TEMPLATE_PREFLIGHT="1",
               TJ_COMPILER_PACKED_TOKENS="0")
    valid = tmp / "valid.tj"
    valid.write_text(SOURCE)
    gui = ROOT / "examples/tj-archive-gui.tj"
    src_file = tmp / "notes.txt"
    src_file.write_text("multiline archive GUI\n")
    cases = [
        ("    let x = []int{1}}\n", "TJ:2:21: unmatched '}'"),
        ("    let x = []int{1}\n    let y = []int{\n 2,\n", "TJ:3:18: unclosed '{'"),
        ("    let x = []int{\n        ,1\n    }\n", ""),
        ("    let x = {1: 2,,}\n", ""),
        ("    let x = []int{\n        1\n        2\n    }\n", ""),
        ('    println(\n        "still a newline"\n    )\n', ""),
        ("    let x = [\n        1\n    ]\n", ""),
        ('    println(f"{[]int{1}[0]}")\n', "unterminated or nested interpolation expression"),
    ]
    invalid = tmp / "invalid.tj"
    empty_struct = tmp / "empty-struct.tj"
    empty_struct.write_text("struct Foo:\n    n: int\n\nfn main():\n    let value = Foo{\n}\n")
    for stage, compiler in zip(("Stage 0", "rebuilt Stage 2"), compilers):
        exe = tmp / "literal-test"
        ir = tmp / "literal.ll"
        previous_ir = None
        modes = {"Go": {}} if stage == "Stage 0" else MODES
        for mode, flags in modes.items():
            settings = dict(env, **flags)
            result = run([compiler, "emit-ir", valid, "-O3", "-o", ir], settings)
            if mode == "packed" and f"direct packed lexer module={valid}" not in result.stderr:
                raise RuntimeError(f"Fixture did not reach the direct packed lexer\n{result.stderr}")
            emitted = ir.read_bytes()
            if previous_ir is not None and emitted != previous_ir:
                raise RuntimeError(f"{stage} {mode} emitted different LLVM IR")
            previous_ir = emitted
            run([compiler, "build", valid, "-O3", "-o", exe], settings)
            output = run([exe], settings).stdout.strip()
            if output != EXPECTED:
                raise RuntimeError(f"{stage} {mode} output {output!r}, want {EXPECTED!r}")
            for body, diagnostic in cases:
                invalid.write_text("fn main():\n" + body)
                run([compiler, "check", invalid], settings, diagnostic)
            # Empty struct syntax reaches the same field check as the inline form.
            run([compiler, "check", empty_struct], settings, "missing field 'n'")
            print(f"{stage} {mode}: strict emission, execution, and syntax diagnostics PASS")

        app = tmp / "archive-gui"
        settings = dict(env, **modes[next(reversed(modes))])
        run([compiler, "build", gui, "-O3", "-o", app], settings)
        archive = Path(run([app, "--test-create-options", tmp, f"literal-{stage}", ".zip",
                            "0", "0", "0", "1", "1", src_file], settings).stdout.strip())
        names = run([app, "--test-browse", archive, tmp], settings).stdout.splitlines()
        if names != [src_file.name]:
            raise RuntimeError(f"{stage} multiline Archive GUI listed {names!r}")
        print(f"{stage}: multiline Archive GUI build, archive creation, and browse PASS")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("compilers", nargs=2, type=Path, metavar="COMPILER",
                        help="Stage 0 followed by rebuilt Stage 2")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="tj-multiline-literals-") as directory:
        qualify([compiler.resolve(strict=True) for compiler in args.compilers], Path(directory))


if __name__ == "__main__":
    main()
