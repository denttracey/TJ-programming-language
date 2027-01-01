#!/usr/bin/env python3
"""Phase 4D: early root death, unused reference fields and reusable constructor packs."""
import argparse
import itertools
import json
import re
import tempfile
from pathlib import Path

from native_elif_only import BASE, MODES, direct, require, run
from native_temporary_allocations import body

FIXTURE = """struct Payload:
    data: bytearray
    n: int
struct Wide:
    a:int
    b:bool
    c:float
fn observe(p:Payload)->int:
    p.data.append(p.n)
    return p.n+len(p.data)
fn branch(flag:bool,n:int)->int:
    let p=Payload{data:bytearray(n),n:7}
    if flag:
        return observe(p)
    let next=bytearray(n)
    next.append(11)
    return 11+len(next)
fn local(n:int)->int:
    let p=Payload{data:bytearray(n),n:7}
    return p.n+len(bytearray(1))
fn useWide(b:Wide)->bool:
    b.a+=1
    return b.b
fn pack(n:int)->int:
    let a=Payload{data:bytearray(4),n:n}
    let b=Wide{a:n+1,b:true,c:1.5}
    let k=observe(a)
    if useWide(b):
        return k+b.a
    return 0
fn alias(n:int)->int:
    let p=Payload{data:bytearray(n),n:3}
    let other=p
    other.data.append(8)
    return len(p.data)
fn keep(flag:bool)->int:
    let p=Payload{data:bytearray(4),n:2}
    var total=0
    if flag:
        total=observe(p)
    else:
        total=len(bytearray(5))
    return total+len(p.data)
fn throwBuffer()->bytearray:
    throw "test"
fn unwind()->int:
    var count=0
    try:
        let p=Payload{data:throwBuffer(),n:4}
        count=p.n
    catch e:
        count=7
    finally:
        count+=1
    return count
fn main():
    let n=parseInt(arg(0))
    println(branch(false,n),branch(true,4),local(3),pack(6))
    println(alias(4),keep(true),keep(false),unwind())
"""


CHURN = """struct Payload:
    data:bytearray
    n:int
fn work(data:bytearray,n:int)->int:
    var total=0
    for i in 0..n:
        let p=Payload{data:data,n:i}
        total+=p.n
    return total+data.length()
fn main():
    println(work(bytearray(4),parseInt(arg(0))))
"""


def stats(stderr):
    peak = re.search(r"TJ GC memory: observed_peak_payload_bytes=(\d+) observed_peak_objects=(\d+)", stderr)
    alloc = re.search(r"TJ alloc site total requests=(\d+) bytes=(\d+)", stderr)
    assert peak and alloc, stderr
    return dict(zip(("peak_payload", "peak_objects", "requests", "bytes"),
                    map(int, (*peak.groups(), *alloc.groups()))))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("compilers", nargs="+", type=Path)
    p.add_argument("--report-json", type=Path)
    args = p.parse_args()
    reports = []
    size = 1048576
    with tempfile.TemporaryDirectory(prefix="tj-lifetime-") as td:
        work = Path(td)
        src = work / "fixture.tj"
        src.write_text(FIXTURE)
        for ci, cc in enumerate(args.compilers):
            cc = cc.resolve()
            modes = {"Go": {}} if ci == 0 else MODES
            for mode, knobs in modes.items():
                env = dict(BASE, TJ_COMPILER_INTERNALS="1", **knobs)
                report = {"compiler": str(cc), "lexer": mode, "executions": 0, "profiles": {}}
                for opt in ("-O2", "-O3"):
                    data = {}
                    for lifetime in ("0", ""):
                        setting = dict(env, TJ_COMPILER_CROSS_BLOCK_LIFETIME=lifetime)
                        ll, exe = work / "fixture.ll", work / "fixture"
                        result = require(run([cc, "emit-ir", src, opt, "-o", ll], setting))
                        direct(result, src, mode)
                        ir = ll.read_text()
                        branch = body(ir, "branch")
                        end = branch.split("sir.b2:")[1]
                        assert end.startswith("\n  store ptr null, ptr %sir.root.") == (lifetime != "0"), (cc, mode, opt, lifetime, branch)
                        pack = body(ir, "pack")
                        assert pack.count("call ptr @tj_struct_direct(") == 2, pack
                        assert pack.count("%sir.scalar.pack = alloca [12 x ptr]") == 1, pack
                        assert len(re.findall(r"call ptr @tj_struct_direct\([^\n]*ptr %sir.scalar.pack\)", pack)) == 2, pack
                        local = body(ir, "local")
                        assert ("call ptr @tj_struct_direct(" in local) == (opt != "-O3"), local
                        # The reference field is actually read/written here; keep the owner.
                        alias = body(ir, "alias")
                        if opt == "-O3":
                            assert "call ptr @tj_struct_direct(" in alias, alias
                        require(run(["sh", "dist/scripts/link-native.sh", "runtime/tj_runtime.c", ll, exe, opt], env))
                        for gc, raw, stress in itertools.product(("full", "generational"), ("0", "1"), ("1", "5")):
                            expected = f"{size+12} 12 8 19\n5 12 9 8"
                            result = require(run([exe, size], dict(env, TJ_GC_MODE=gc, TJ_UNBOXED_FIELDS=raw,
                                    TJ_GC_STRESS_EVERY=stress, TJ_ALLOC_SITE_PROFILE="1", TJ_RUNTIME_PROFILE="1")))
                            assert result.stdout.strip() == expected, (cc, opt, gc, result.stdout, result.stderr)
                            report["executions"] += 1
                            if raw == "1" and stress == "1":
                                data.setdefault(gc, {})["off" if lifetime == "0" else "on"] = stats(result.stderr)
                    for gc, row in data.items():
                        # Root clearing changes liveness, not allocation requests.
                        assert row["on"]["requests"] == row["off"]["requests"], row
                        assert row["on"]["bytes"] == row["off"]["bytes"], row
                        if gc == "full":
                            assert row["on"]["peak_payload"] + size // 2 < row["off"]["peak_payload"], row
                        print(f"{cc.name} {mode} {opt} {gc}: peak payload {row['off']['peak_payload']} -> {row['on']['peak_payload']} bytes", flush=True)
                    report["profiles"][opt] = data
                churn_src = work / "churn.tj"
                churn_src.write_text(CHURN)
                ll, exe = work / "churn.ll", work / "churn"
                result = require(run([cc, "emit-ir", churn_src, "-O3", "-o", ll], env))
                direct(result, churn_src, mode)
                churn = body(ll.read_text(), "work")
                assert "call ptr @tj_struct_direct(" not in churn, churn
                assert "call ptr @tj_struct_fixed(" not in churn, churn
                require(run(["sh", "dist/scripts/link-native.sh", "runtime/tj_runtime.c", ll, exe, "-O3"], env))
                report["churn"] = {}
                for gc in ("full", "generational"):
                    profiles = []
                    for n in (100, 10100):
                        result = require(run([exe, n], dict(env, TJ_GC_MODE=gc, TJ_GC_STRESS_EVERY="1",
                                    TJ_ALLOC_SITE_PROFILE="1", TJ_RUNTIME_PROFILE="1")))
                        assert result.stdout.strip() == str(n*(n-1)//2+4), result.stdout
                        profiles.append(stats(result.stderr))
                    assert profiles[0]["requests"] == profiles[1]["requests"], profiles
                    assert profiles[0]["bytes"] == profiles[1]["bytes"], profiles
                    report["churn"][gc] = profiles
                    print(f"{cc.name} {mode} {gc}: constant allocation requests {profiles[0]['requests']} across 100 to 10100 iterations", flush=True)
                reports.append(report)
                print(f"{cc.name} {mode}: {report['executions']} GC/lifetime executions and 4 churn runs PASS", flush=True)
    if args.report_json:
        args.report_json.write_text(json.dumps({"schema": 1, "reports": reports}, indent=2) + "\n")
    print("Temporary lifetime qualification: PASS", flush=True)


if __name__ == "__main__":
    main()
