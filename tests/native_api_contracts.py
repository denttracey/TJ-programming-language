#!/usr/bin/env python3
"""Qualify typed failures, command arguments, unwind, tasks and mailbox payloads."""

import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
BASE = dict(os.environ, TJ_PATH=str(ROOT), TJ_COMPILER_BACKEND="strict")
PROGRAM = r'''import "lib/concurrency"

struct Payload:
    name: string
    values: []int

fn verify(value: bool, message: string):
    if !value:
        throw Error("Assertion", message)

fn record(log: []int, item: int):
    push(log, item)

fn reject(log: []int):
    record(log, 5)
    throw Error("Cleanup", "late cleanup failure")

fn leave(log: []int) -> Payload:
    with record(log, 1), record(log, 2):
        record(log, 3)
        return Payload{name: "returned", values: []int{42}}

fn unwind(log: []int):
    try:
        with record(log, 4), reject(log):
            throw Error("Body", "earlier body failure")
    catch error: Error:
        verify(errorCode(error) == "Cleanup", "cleanup did not override pending failure")
    for step in 0..3:
        with record(log, step + 6):
            if step == 0:
                continue
            break
    var cleanupValue = 0
    with record(log, cleanupValue):
        record(log, 8)
        cleanupValue = 9

fn send(mailbox: concurrency::Mailbox[Payload]) -> int:
    concurrency::send[Payload](mailbox, Payload{name: "first", values: []int{40, 2}})
    concurrency::send[Payload](mailbox, Payload{name: "second", values: []int{7}})
    return 9

fn receive(mailbox: concurrency::Mailbox[Payload], name: string, value: int):
    match concurrency::tryReceive[Payload](mailbox):
        Some(payload):
            verify(payload.name == name && payload.values[0] == value, "mailbox order or reference handoff")
        None:
            throw Error("Failure", "mailbox lost payload")

fn tasks():
    let mailbox = concurrency::mailbox[Payload](2)
    with concurrency::destroyMailbox[Payload](mailbox):
        let task: Task = spawn(send, mailbox)
        let boxed: any = task
        verify(isType(boxed, "Task") && !isInt(boxed), "task handle lost nominal identity")
        let available = Option[Task].Some(asType(boxed, "Task"))
        match available:
            Some(handle):
                verify(join(handle) == 9, "unexpected task result")
            None:
                throw Error("Failure", "task missing")
        verify(!concurrency::trySend[Payload](mailbox, Payload{name: "extra", values: []int{0}}), "full mailbox accepted value")
        receive(mailbox, "first", 40)
        concurrency::send[Payload](mailbox, Payload{name: "wrapped", values: []int{1}})
        receive(mailbox, "second", 7)
        receive(mailbox, "wrapped", 1)
        match concurrency::tryReceive[Payload](mailbox):
            Some(payload):
                throw Error("Failure", "empty mailbox returned stale payload")
            None:
                return

fn failure(mode: int, path: string):
    if mode == 0:
        parseInt("1x")
    elif mode == 1:
        parseInt("9223372036854775808")
    elif mode == 2:
        let m: map[string]any = {"x": 0}
        verify(mapInt(m, "x") == 0, "valid zero")
        mapInt(m, "missing")
    elif mode == 3:
        let value: any = "7"
        asInt(value)
    elif mode == 4:
        verify(5 / len("") == 0, "division returned")
    elif mode == 5:
        writeBytes(path, "cannot write here".encode())
    else:
        readBytes(path + "/missing-file")

fn main():
    let sample = Error("Sample", "example message")
    verify(errorCode(sample) == "Sample" && errorMessage(sample) == "example message", "error value construction")
    let argv = args()
    verify(len(argv) == 4, "executable name or empty argument handling")
    verify(argv[0] == "" && argv[1] == "mid" && argv[2] == "", "empty arguments lost")
    verify(parseInt("+42") == 42, "checked decimal parsing changed")
    verify("é猫x".slice(1, 2) == "猫x" && "é猫x".slice(-2, 1) == "é", "string slice")
    let log = []int{}
    let value = leave(log)
    verify(value.name == "returned" && value.values[0] == 42, "returned object lost")
    unwind(log)
    let expected = []int{3, 2, 1, 5, 4, 6, 7, 8, 9}
    verify(len(log) == len(expected), "cleanup count")
    for i in 0..len(expected):
        verify(log[i] == expected[i], "cleanup order")
    let codes = []string{"InvalidInteger", "IntegerRange", "MissingKey", "TypeMismatch", "DivisionByZero", "IOError", "RuntimeError"}
    for i in 0..len(codes):
        try:
            failure(i, argv[3])
            throw Error("Failure", "failure did not raise a typed error")
        catch error: Error:
            verify(errorCode(error) == codes[i] && len(errorMessage(error)) > 0, "wrong error code")
    tasks()
    println("API contracts: PASS")
'''
NEGATIVES = [
    ("fn main():\n    arg(0)\n", "arg"),
    ('fn main():\n    toInt("1")\n', "toInt"),
    ('fn main():\n    substr("x", 0, 1)\n', "substr"),
    ('fn main():\n    raiseError("Code", "message")\n', "raiseError"),
    ('fn main():\n    throw "legacy"\n', "throw requires an Error"),
    ('fn main():\n    try:\n        throw Error("Example", "message")\n'
     '    catch raised: string:\n        println(raised)\n', "catch string"),
    ("fn main():\n    join(1)\n", "Task"),
    ("fn main():\n    taskCancel(1)\n", "Task"),
    ("fn main():\n    with 1:\n        println(1)\n", "with requires a cleanup call"),
    ('''import "lib/concurrency"
fn main():
    let box = concurrency::mailbox[int](1)
    concurrency::send[int](box, "wrong")
''', "argument"),
]


def run(command, env=BASE, **kwargs):
    return subprocess.run(command, cwd=ROOT, env=env, timeout=180,
                          capture_output=True, text=True, **kwargs)


def require(result):
    if result.returncode:
        raise RuntimeError(f"{result.args} exited {result.returncode}\n{result.stdout}{result.stderr}")
    return result.stdout


def main():
    for compiler in sys.argv[1:] or ["./tjc", "./tjc-stage2-rebuilt"]:
        compiler = Path(compiler).resolve(strict=True)
        with tempfile.TemporaryDirectory(prefix="tj-api-contracts-") as directory:
            work = Path(directory)
            source, executable = work / "program.tj", work / "program"
            source.write_text(PROGRAM)
            for profile in ("-O0", "-O3"):
                require(run([compiler, "build", source, profile, "-o", executable]))
                for mode in ("full", "generational"):
                    for fibers in ("0", "1"):
                        env = dict(BASE, TJ_GC_MODE=mode, TJ_GC_STRESS_EVERY="1",
                                   TJ_REQUIRE_GC="1", TJ_ENABLE_FIBERS=fibers)
                        output = require(run(["synthetic argv[0]", "", "mid", "", str(work)],
                                             env, executable=executable))
                        assert output == "API contracts: PASS\n", output
            for program, diagnostic in NEGATIVES:
                source.write_text(program)
                result = run([compiler, "check", source])
                assert result.returncode == 1 and diagnostic in result.stderr, result.stderr
        print(f"{compiler.name}: API contracts, 8 native profiles and {len(NEGATIVES)} compile-time rejections PASS")


if __name__ == "__main__":
    main()
