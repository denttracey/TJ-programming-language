#!/usr/bin/env python3
"""Prove source-level allocation elimination, semantic parity and shared guards."""
import itertools
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
SOURCE = """import "native/concurrency"
fn lengthWork(a: []int, n: int) -> int:
    var result = 0
    for i in 0..n:
        result += len(a)
    return result

fn worker(a: []int) -> int:
    return lengthWork(a, 200)

fn main():
    let a = []int{1, 2, 3}
    let n = parseInt(arg(0))
    println(lengthWork(a, n))
    var total = 0
    for x in a:
        total += x
    let text = "Aé"
    let data = bytesFromHex("00ff07")
    let buffer = bytearray(3)
    let m = {"a": 1, "b": 2}
    let dynamic: any = a
    println(total, len(text), len(data), len(buffer), len(m), len(dynamic))
    let t1 = spawn(worker, a)
    let t2 = spawn(worker, a)
    println(join(t1) + join(t2))
"""

SCALAR_SOURCE = """fn work(b: bytearray, m: map[int]int, refs: []string, n: int) -> int:
    var total = 0
    for i in 0..n:
        total += b.length()
        b.append(i % 256)
        b.consume(1)
        if mapHas(m,i % 2):
            total += mapGet(m,i % 2,0)
        total += len(refs[i % 2])
    return total

fn fallback(b: bytearray) -> int:
    b.append(7)
    return 9

fn mapChecks(b: bytearray, m: map[int]int) -> int:
    let sm: map[string]int = {"hit": 5}
    let dynamic: map[string]any = {"v": "12"}
    let sum=mapGet(m,0,fallback(b))+mapGet(m,100,3)+mapGet(sm,"hit",2)+mapGet(sm,"miss",6)+mapInt(dynamic,"v")
    b.reserve(32)
    b.writeAt(0, bytesFromHex("ff"))
    if b.readAt(0,1).hex() != "ff" || b.length()!=1:
        throw "buffer mismatch"
    try:
        b.append(256)
        throw "unexpected success"
    catch err:
        if toString(err)!="invalid bytearray operation":
            throw err
    return sum

fn privateRefs(a: string, b: string, flag: bool) -> string:
    if flag:
        let values: []string = [a,b]
        values[1] = a
        return values[1]
    return b

fn freshLoop(n: int) -> int:
    var total=0
    for i in 0..n:
        let x: []string = ["x", "yz"]
        total+=len(x)
    return total

fn main():
    let b=bytearray()
    let m: map[int]int = {0: 4, 1: 8}
    let refs: []string = ["a","bc"]
    println(work(b,m,refs,parseInt(arg(0))))
    println(mapChecks(b,m), privateRefs("x","y",true), freshLoop(2))
"""

def run(cmd, env):
    r = subprocess.run(list(map(str, cmd)), cwd=ROOT, env=env, capture_output=True,
                       text=True, timeout=300)
    if r.returncode:
        raise AssertionError((cmd, r.returncode, r.stdout, r.stderr))
    return r

def main():
    env = {k: v for k, v in os.environ.items() if not k.startswith("TJ_")
           or k in ("TJ_CACHE_DIR", "TJ_BUILD_SCRIPTS_ROOT")}
    env.update(TJ_PATH=str(ROOT), TJ_COMPILER_BACKEND="strict",
               TJ_COMPILER_WORKERS="1", TJ_REQUIRE_GC="1", TJ_RUNTIME_PROFILE="1")
    with tempfile.TemporaryDirectory(prefix="tj-allocation-sources-") as d:
        work = Path(d)
        unit = work / "unit"
        libs = ["-ldl", "-lm"] if sys.platform.startswith("linux") else ["-lm"]
        run([os.getenv("CC", "clang"), "-O2", "-pthread",
             ROOT / "tests/native_allocation_sources_unit.c", "-o", unit, *libs], env)
        for gc, raw, compact, ownership, mode in itertools.product(
                ("full", "generational"), ("0", "1"), ("0", "1"), ("0", "1"), ("serial", "parallel")):
            r = run([unit, mode], dict(env, TJ_GC_MODE=gc, TJ_UNBOXED_ARRAYS=raw,
                                       TJ_COMPACT_VALUES=compact,TJ_DISABLE_OWNERSHIP=ownership))
            assert "Allocation sources: PASS" in r.stdout, r.stdout
        print("Raw lengths, buffer/map, compact refs and copy guards: 32/32 configurations PASS", flush=True)
        src = work / "length.tj"
        src.write_text(SOURCE)
        for compiler in sys.argv[1:]:
            ll, exe = work / "length.ll", work / "length"
            run([Path(compiler).resolve(), "emit-ir", src, "-O3", "-o", ll], env)
            ir = ll.read_text()
            body = re.search(r"^define [^\n]*@tj_fn_lengthWork\([^\n]*\) \{\n(.*?)^\}", ir, re.M | re.S)
            assert body and "call i64 @tj_len_raw(" in body[1], compiler
            assert "call ptr @tj_len(" not in body[1] and "call ptr @tj_parallel_len(" not in body[1], compiler
            assert "call ptr @tj_int(" not in body[1], compiler
            assert "call i64 @tj_sequence_len_raw(" in ir, compiler
            run(["sh", "dist/scripts/link-native.sh", "runtime/tj_runtime.c", ll, exe, "-O3"], env)
            for gc, fibers in itertools.product(("full", "generational"), ("0", "1")):
                requests = []
                for n in (10, 1010):
                    r = run([exe, n], dict(env, TJ_GC_MODE=gc, TJ_ENABLE_FIBERS=fibers))
                    expected = f"{n*3}\n6 2 3 3 2 3\n1200\n"
                    assert r.stdout == expected, (compiler, r.stdout, expected)
                    m = re.search(r"TJ GC allocations: requests=(\d+)", r.stderr)
                    assert m, r.stderr
                    requests.append(int(m[1]))
                assert requests[0] == requests[1], (compiler, gc, fibers, requests)
                r = run([exe, 14], dict(env, TJ_GC_MODE=gc, TJ_ENABLE_FIBERS=fibers,
                                        TJ_GC_STRESS_EVERY="1"))
                assert r.stdout == "42\n6 2 3 3 2 3\n1200\n", r.stdout
                print(f"{compiler}: {gc} fibers={fibers}: allocations {requests[0]} -> {requests[1]}, forced GC PASS", flush=True)
        scalar = work / "scalar.tj"
        scalar.write_text(SCALAR_SOURCE)
        for compiler in sys.argv[1:]:
            ll, exe = work / "scalar.ll", work / "scalar"
            run([Path(compiler).resolve(), "emit-ir", scalar, "-O3", "-o", ll], env)
            ir = ll.read_text()
            def body(name, text):
                return re.search(r"^define [^\n]*@tj_fn_"+name+r"\([^\n]*\) \{\n(.*?)^\}",text,re.M|re.S)[1]
            fn=body("work",ir)
            for symbol in ("tj_buffer_length_raw","tj_buffer_append_raw","tj_buffer_consume_raw",
                           "tj_map_has_int_raw","tj_map_get_int_raw","tj_array_index_ref_raw"):
                assert "@"+symbol+"(" in fn,(compiler,symbol,fn)
            assert "call ptr @tj_int(" not in fn,fn
            for symbol in ("tj_map_int_i64","tj_map_get_string_int_raw","tj_buffer_reserve_raw",
                           "tj_buffer_write_at_raw","tj_buffer_read_at_raw"):
                assert "@"+symbol+"(" in ir,(compiler,symbol)
            assert "@tj_array_fixed(" not in body("privateRefs",ir),body("privateRefs",ir)
            clears=body("freshLoop",ir).count("store ptr null, ptr %sir.root.")
            off=work/"off.ll"
            run([Path(compiler).resolve(),"emit-ir",scalar,"-O3","-o",off],
                dict(env,TJ_COMPILER_LOOP_ROOT_LIFETIME="0"))
            old_clears=body("freshLoop",off.read_text()).count("store ptr null, ptr %sir.root.")
            assert clears>old_clears,(compiler,clears,old_clears)
            run(["sh","dist/scripts/link-native.sh","runtime/tj_runtime.c",ll,exe,"-O3"],env)
            for gc,fibers in itertools.product(("full","generational"),("0","1")):
                requests=[]
                for n in (10,1010):
                    r=run([exe,n],dict(env,TJ_GC_MODE=gc,TJ_ENABLE_FIBERS=fibers))
                    assert r.stdout==f"{n*15//2}\n30 x 4\n",r.stdout
                    requests.append(int(re.search(r"TJ GC allocations: requests=(\d+)",r.stderr)[1]))
                assert requests[0]==requests[1],(compiler,gc,fibers,requests)
                r=run([exe,14],dict(env,TJ_GC_MODE=gc,TJ_ENABLE_FIBERS=fibers,
                                    TJ_GC_STRESS_EVERY="1"))
                assert r.stdout=="105\n30 x 4\n",r.stdout
                print(f"{compiler}: scalar buffers/maps and ref indexing: {gc} fibers={fibers}, allocations {requests}, roots {old_clears}->{clears}: PASS",flush=True)
        print("Source allocation regression: PASS", flush=True)
if __name__ == "__main__":
    main()
