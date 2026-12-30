#!/usr/bin/env python3
"""Typed sum, error, numeric and metadata qualification, both native compilers."""
import os, subprocess, sys, tempfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];os.chdir(ROOT)
ENV={k:v for k,v in os.environ.items() if k in ("TJ_CACHE_DIR", "TJ_BUILD_SCRIPTS_ROOT") or not k.startswith('TJ_')}
EXPECTED=b'''9
0
cleanup
7
42
9223372036854775807
-9223372036854775808
-9223372036854775808
9223372036854775807
true
parse rejected
parse rejected
parse rejected
parse rejected
parse rejected
invalid bencode or integer outside signed 64-bit range
invalid field length
total file length exceeds signed 64-bit range
typed results: PASS
'''
PREFIX='enum E:\n    A(n: int)\n    B\n'
NEGATIVE=[
 'enum int:\n    A\nfn main():\n    println(int.A)\n',
 PREFIX+'fn main():\n    println(E{})\n',
 PREFIX+'fn main():\n    match E.A(1):\n        A(n):\n            println(n)\n',
 PREFIX+'fn main():\n    match E.B:\n        A(n):\n            println(n)\n        A(m):\n            println(m)\n        B:\n            println(0)\n',
 PREFIX+'fn main():\n    println(E.A("no"))\n',
 PREFIX+'fn main():\n    println(E.A())\n',
 PREFIX+'fn main():\n    println(E.C)\n',
 PREFIX+'fn main():\n    match E.A(1):\n        A:\n            println(1)\n        B:\n            println(0)\n',
 PREFIX+'fn main():\n    match 1:\n        A(n):\n            println(n)\n        B:\n            println(0)\n',
 PREFIX+'fn main():\n    match E.A(1):\n        A(n):\n            n = 2\n        B:\n            println(0)\n',
 'enum E:\n    A\n    A\nfn main():\n    println(1)\n',
 'enum E:\n    A(n: int, n: int)\nfn main():\n    println(1)\n',
 PREFIX+'fn main():\n    println(E{__tj_local_enum_tag: 0, __tj_local_enum_payload: false})\n',
]

# R56 rejected this fixture because F declares the same variants as E.
FORMERLY_AMBIGUOUS = PREFIX + """enum F:
    A(n: int)
    B
fn main():
    match E.A(1):
        A(n):
            println(n)
        B:
            println(0)
"""

SHARED_VARIANTS = """enum A:
    Ready(value: int)
    Closed
enum B:
    Ready(value: int)
    Closed
fn shared() -> int:
    match A.Ready(1):
        Ready(n):
            return n
        Closed:
            return 0
"""

MODULE = """namespace event_api
enum EventKind:
    Idle
    Closed
enum OtherKind:
    Idle
    Closed
struct Event:
    kind: event_api::EventKind
fn event() -> event_api::Event:
    return event_api::Event{kind: event_api::EventKind.Idle}
"""

PATTERNS = 'import "event_api" as gui\n\n' + SHARED_VARIANTS + """
fn next(counter: []int) -> Option[Result[int,string]]:
    counter[0] += 1
    return Option[Result[int,string]].Some(Result[int,string].Ok(42))

fn dynamic(value: any) -> int:
    match value:
        A.Ready(n):
            return n
        Closed:
            return 0

fn unique(value: any) -> int:
    match value:
        Only:
            return 1

fn withDefault(value: int = 7) -> Option[int]:
    return Option[int].Some(value)

enum Single:
    Only

fn main():
    println(shared())
    let event = gui::event()
    let Idle = 8
    match event.kind:
        Idle:
            println(Idle)
        gui::EventKind.Closed:
            println(0)
    let counter = [0]
    let message = "outer"
    match next(counter):
        Some(message):
            match message:
                Ok(message):
                    println(message)
                Err(failure):
                    println(failure)
        None:
            println("none")
    println(message, counter[0])
    match withDefault():
        Option[int64].Some(n):
            println(n)
        None:
            println(0)
    println(dynamic(A.Ready(9)), unique(Single.Only))
    try:
        println(dynamic(B.Ready(9)))
    catch error:
        println("wrong dynamic enum rejected")
"""
PATTERN_OUTPUT = b"1\n8\n42\nouter 1\n7\n9 1\nwrong dynamic enum rejected\n"


MATCH_PIPELINE = """fn defaultNumber(value: int = 5) -> int:
    return value

trait ReadNumber:
    fn readNumber(self) -> Option[int]:
        return Option[int].Some(self.number)

class Base with ReadNumber:
    number: int
    fn init(self, number: int):
        self.number = number
    fn add(self, value: int) -> int:
        return self.number + value

class Derived extends Base:
    fn init(self, number: int):
        super().init(number)
    fn inspect(self) -> int:
        match super().readNumber():
            Some(n):
                return super.add(defaultNumber()) + self.add(n)
            None:
                return 0

fn readLocal(counter: []int) -> int:
    fn local(step: int) -> Option[int]:
        return Option[int].Some(step)
    fn finish(value: int) -> int:
        return value + 1
    counter[0] += 1
    match local(defaultNumber()):
        Some(n):
            return finish(n + defaultNumber())
        None:
            return 0

fn callTarget() -> Option[int]:
    return Option[int].Some(12)

enum FirstMatch:
    Value(n: int)
    Empty
enum SecondMatch:
    Value(n: int)
    Empty

trait SharedRead:
    fn read(self) -> int:
        match self.subject():
            Value(n):
                return n
            Empty:
                return 0

class FirstReader with SharedRead:
    fn subject(self) -> FirstMatch:
        return FirstMatch.Value(4)

class SecondReader with SharedRead:
    fn subject(self) -> SecondMatch:
        return SecondMatch.Value(9)

fn main():
    let counter = [0]
    let item = Derived(4)
    println(readLocal(counter), counter[0], item.inspect())
    let read = fnref[Option[int]](callTarget)
    match read():
        Some(n):
            println(n)
        None:
            println(0)
    println(FirstReader().read(), SecondReader().read())
"""


TRAIT_DECLARATION = """trait Trait:
    fn value(self) -> int:
        struct Local:
            value: int
        return 42
class Concrete with Trait:
    fn init(self):
        return
fn main():
    println(Concrete().value())
"""


def match_case(value, arms, before=""):
    source = "fn main():\n"
    if before:
        source += f"    {before}\n"
    source += f"    match {value}:\n"
    for arm, body in arms:
        source += f"        {arm}:\n            {body}\n"
    return source


def check_enum_patterns(compiler, root, binary):
    (root / "event_api.tj").write_text(MODULE)
    source = root / "patterns.tj"
    for fixture in (FORMERLY_AMBIGUOUS, TRAIT_DECLARATION):
        source.write_text(fixture)
        checked = run([compiler, "check", source])
        assert checked.returncode == 0, (compiler, checked.stdout, checked.stderr)
    source.write_text(PATTERNS)
    built = run([compiler, "build", source, "-O3", "-o", binary])
    assert built.returncode == 0, (compiler, built.stdout, built.stderr)
    for collector in ("full", "generational"):
        result = run([binary], dict(ENV, TJ_GC_MODE=collector, TJ_GC_STRESS_EVERY="1"))
        assert result.returncode == 0 and result.stdout == PATTERN_OUTPUT, (
            compiler, collector, result.stdout, result.stderr
        )

    source.write_text(MATCH_PIPELINE)
    built = run([compiler, "build", source, "-O3", "-o", binary])
    assert built.returncode == 0, (compiler, built.stdout, built.stderr)
    for collector in ("full", "generational"):
        result = run([binary], dict(ENV, TJ_GC_MODE=collector, TJ_GC_STRESS_EVERY="1"))
        assert result.returncode == 0 and result.stdout == b"11 1 17\n12\n4 9\n", (
            compiler, collector, result.stdout, result.stderr
        )
    print(f"{compiler}: match defaults, local helpers, trait/super and callable dispatch PASS")

    option = "Option[int].Some(1)"
    some = ("Some(x)", "println(x)")
    none = ("None", "println(0)")
    ready = ("Ready(n)", "println(n)")
    closed = ("Closed", "println(0)")
    any_enum = "let value: any = A.Ready(1)"
    cases = [
        ("wildcard", match_case(option, [some, ("_", "println(0)")]),
         ("wildcard match arms are unsupported",)),
        ("default", match_case(option, [some, ("else", "println(0)")]),
         ("default match arms are unsupported",)),
        ("bare typo", match_case(option, [("Som", "println(0)"), none], "let Som = 1"),
         ("unknown match variant Som", "Option[int]")),
        ("empty variant payload", match_case(option, [some, ("None(x)", "println(x)")]),
         ("wrong payload arity for None", "expected 0, got 1")),
        ("missing variant payload", match_case(option, [("Some", "println(1)"), none]),
         ("wrong payload arity for Some", "expected 1, got 0")),
        ("mixed duplicate", match_case(option, [some, ("Option[int].Some(n)", "println(n)"), none]),
         ("duplicate match variant Some",)),
        ("non-enum subject", match_case("1", [some, none]),
         ("match scrutinee must be an enum", "int")),
        ("wrong qualified enum", SHARED_VARIANTS + match_case("A.Ready(1)", [("B.Ready(n)", "println(n)"), closed]),
         ("qualified match pattern names B", "scrutinee has enum type A")),
        ("wrong generic Option", match_case(option, [("Option[string].Some(n)", "println(n)"), none]),
         ("qualified match pattern names Option[string]", "scrutinee has enum type Option[int]")),
        ("wrong generic Result", match_case("Result[int,string].Ok(1)", [
            ("Result[int,int].Ok(n)", "println(n)"), ("Err(e)", "println(e)"),
        ]), ("qualified match pattern names Result[int, int]", "scrutinee has enum type Result[int, string]")),
        ("wrong user generic enum",
         "enum Choice[T]:\n    Present(value: T)\n    Absent\n" +
         match_case("Choice[int].Present(1)", [
             ("Choice[string].Present(n)", "println(n)"), ("Absent", "println(0)"),
         ]), ("qualified match pattern names Choice[string]", "scrutinee has enum type Choice[int]")),
        ("unknown qualifier", match_case(option, [("Missing.Some(n)", "println(n)"), none]),
         ("unknown enum qualifier Missing",)),
        ("any multiple enums", SHARED_VARIANTS + match_case("value", [ready, closed], any_enum),
         ("ambiguous match on any", "qualify an arm")),
        ("any variant declared nowhere", SHARED_VARIANTS + match_case("value", [("Typo", "println(0)")], any_enum),
         ("unknown match variant Typo", "no enum declares it")),
        ("any variants from separate enums", SHARED_VARIANTS + "enum D:\n    Other\n" +
         match_case("value", [ready, ("Other", "println(0)")], any_enum),
         ("no enum matches all variants",)),
        ("conflicting qualifiers with any", SHARED_VARIANTS + match_case("value", [
            ("A.Ready(n)", "println(n)"), ("B.Closed", "println(0)"),
        ], any_enum), ("conflicting match enum qualifiers A and B",)),
        ("non-exhaustive", match_case(option, [some]), ("non-exhaustive match for Option[int]",)),
        ("binding confined to its arm", match_case(option, [some, ("None", "println(x)")]),
         ("undefined variable 'x'",)),
        ("binding confined to the match", match_case(option, [some, none]) + "    println(x)\n",
         ("undefined variable 'x'",)),
        ("nested destructuring unsupported",
         match_case("Option[Result[int,string]].None", [("Some(Ok(x))", "println(x)"), none]),
         ("nested match patterns are unsupported",)),
    ]
    for name, fixture, messages in cases:
        source.write_text(fixture)
        result = run([compiler, "check", source])
        details = (result.stdout + result.stderr).decode()
        assert result.returncode != 0 and all(message in details for message in messages), (
            compiler, name, result.returncode, details
        )
    print(f"{compiler}: enum match inference, 2 GC-stress executions and {len(cases)} diagnostics PASS")


def run(args,env=ENV):return subprocess.run(list(map(str,args)),env=env,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=240)
with tempfile.TemporaryDirectory(prefix='tj-sums-') as tmp:
 d=Path(tmp);src=d/'bad.tj';binary=d/'program'
 for compiler in sys.argv[1:] or ['./tjc','./tjc-stage2-rebuilt']:
  for i,text in enumerate(NEGATIVE):
   src.write_text(text);r=run([compiler,'check',src]);assert r.returncode!=0,(compiler,'accepted negative',i,r.stdout,r.stderr)
  n=0
  for profile in ['-O0','-O3','-Os']:
   r=run([compiler,'build','examples/typed_results_test.tj',profile,'-o',binary]);assert r.returncode==0,(compiler,r.stdout,r.stderr)
   for gc in ['full','generational']:
    r=run([binary],dict(ENV,TJ_GC_MODE=gc,TJ_GC_STRESS_EVERY='1'));assert r.returncode==0 and r.stdout==EXPECTED,(compiler,profile,gc,r.stdout,r.stderr);n+=1
  print(f'{compiler}: {len(NEGATIVE)} negative enum cases, {n} native GC/profile executions PASS',flush=True)
  check_enum_patterns(compiler, d, binary)
