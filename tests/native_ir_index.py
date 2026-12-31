#!/usr/bin/env python3
"""Compile the canonical TJ occurrence-index routines and check edit deltas.

Extract only the small index component so the test exercises actual self-hosted
source, without having to build the complete compiler for every configuration.
"""
import os
import pathlib
import re
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
os.chdir(ROOT)
BASE = {k: v for k, v in os.environ.items() if k in ("TJ_CACHE_DIR", "TJ_BUILD_SCRIPTS_ROOT") or not k.startswith('TJ_')}
SOURCE = pathlib.Path('selfhost/llvmgen.tj').read_text()
COMPILERS = sys.argv[1:] or ['./tjc', './tjc-stage2-rebuilt']


def extract(kind, name):
    match = re.search(r'(?m)^' + kind + r' ' + name + r'(?:\(|:)', SOURCE)
    assert match, name
    lines = SOURCE[match.start():].splitlines(keepends=True)
    end = 1
    while end < len(lines) and (not lines[end].strip() or lines[end][0].isspace()):
        end += 1
    return ''.join(lines[:end]) + '\n'


CODE = '''struct IRGen:\n    out: []string\n    entryIndex: int\n\n''' + extract('struct', 'IRUseCache') + ''.join(extract('fn', name) for name in
    ('irPrefixAdjust', 'irIndexAdjust', 'irUseCount', 'irEnsureUseIndex', 'irRewriteChunk',
     'irScalarRoundTrip', 'irStackBoxConsumer', 'irStackBoxes')) + r'''
fn expect(counts: map[string]int, name: string, value: int):
    if irUseCount(counts, name) != value:
        throw Error("Failure", "index mismatch " + name + " got " + intToString(irUseCount(counts, name)))
fn check(mode: int):
    let exact: bool = mode != 1
    let prefixes: bool = mode != 2
    let c: IRUseCache = IRUseCache{exact: {"": 0}, prefix: {"": 0}, ready: false, wantExact: exact, wantPrefix: prefixes}
    let first: string = "%v10 = call ptr @tj_int(i64 %v1)\n"
    let second: string = "store ptr %v10, ptr %tj.gc.r1\n"
    let third: string = "; %v10x %v1 %arg.slot0\n"
    irIndexAdjust(c, first + second + third, 1, true)
    if exact:
        expect(c.exact, "%v10", 2)
        expect(c.exact, "%v1", 2)
        expect(c.exact, "%v10x", 1)
        expect(c.exact, "%tj.gc.r1", 1)
    if prefixes:
        expect(c.prefix, "%v1", 5)
        expect(c.prefix, "%v10", 3)
    irIndexAdjust(c, first, -1, false)
    irIndexAdjust(c, second, -1, false)
    irIndexAdjust(c, "%v100 = load ptr, ptr %arg.slot0\n; %v1%v11\n", 1, false)
    irIndexAdjust(c, "", 1, false)
    if exact:
        expect(c.exact, "%v10", 0)
        expect(c.exact, "%v1", 2)
        expect(c.exact, "%v100", 1)
        expect(c.exact, "%v11", 1)
        expect(c.exact, "%arg.slot0", 2)
        expect(c.exact, "%tj.gc.r1", 0)
    if prefixes:
        expect(c.prefix, "%v1", 5)
        expect(c.prefix, "%v10", 2)
        expect(c.prefix, "%v100", 1)
        expect(c.prefix, "%v11", 1)
# The optimizer, not merely the tokenizer, must distinguish %v1 from
# %v10. An actual extra use of %v1 must still reject both rewrites.
fn checkScalar(stack: bool, escape: bool):
    let g: IRGen = IRGen{out: ["entry:\n", "  %v1 = call ptr @tj_int(i64 7)\n", "  %tj.gc.r0 = getelementptr ptr, ptr %tj.gc.roots, i64 0\n  store ptr %v1, ptr %tj.gc.r0\n", "  call void @tj_gc_poll()\n", "  %v2 = call i64 @tj_unbox_int(ptr %v1)\n", "  call void @tj_gc_poll()\n", "  %v10 = add i64 1, 2\n"], entryIndex: 0}
    if escape:
        push(g.out, "  store ptr %v1, ptr %shared\n")
    let c: IRUseCache = IRUseCache{exact: {"": 0}, prefix: {"": 0}, ready: false, wantExact: true, wantPrefix: false}
    if stack:
        irStackBoxes(g, c)
    else:
        irScalarRoundTrip(g, c)
    let body: string = joinStrings(g.out, "")
    if escape:
        if body.find("%v1 = call ptr @tj_int(") < 0 || body.find("store ptr %v1, ptr %shared") < 0:
            throw Error("Failure", "escaping scalar was rewritten")
    else:
        if body.find("%v1 = call ptr @tj_int(") >= 0 || body.find("%v10 = add i64 1, 2") < 0:
            throw Error("Failure", "unrelated identifier blocked scalar rewrite")
        if stack && body.find("call void @tj_scalar_stack_int(ptr %v1, i64 7)") < 0:
            throw Error("Failure", "expected stack promotion")
        if !stack && body.find("%v2 = select i1 true, i64 7, i64 7") < 0:
            throw Error("Failure", "expected scalar roundtrip elimination")
    let polls: []string = split(body, "call void @tj_gc_poll()")
    if len(polls) != 3:
        throw Error("Failure", "GC polls changed")
fn main():
    checkScalar(false, false)
    checkScalar(false, true)
    checkScalar(true, false)
    checkScalar(true, true)
    check(0)
    check(1)
    check(2)
    println("Incremental IR occurrence index: PASS")
'''

with tempfile.TemporaryDirectory(prefix='tj-ir-index-') as d:
    source = pathlib.Path(d)/'test.tj'
    source.write_text(CODE)
    ir, exe = pathlib.Path(d)/'test.ll', pathlib.Path(d)/'test'
    for compiler in COMPILERS:
        env = dict(BASE, TJ_PRECISE_ROOTS='1', TJ_ROOT_LIVENESS='1',
                   TJ_STACK_BOXES='1', TJ_SCALAR_REPLACE='1')
        subprocess.run([compiler, 'emit-ir', str(source), '-o', str(ir)], env=env, check=True, timeout=180)
        subprocess.run(['sh', 'dist/scripts/link-native.sh', 'runtime/tj_runtime.c', str(ir), str(exe), '-O3'], env=BASE, check=True, timeout=180)
        for stress in ('1', '10'):
            result = subprocess.run([str(exe)], env=dict(BASE, TJ_GC_STRESS_EVERY=stress, TJ_REQUIRE_GC='1'), capture_output=True, text=True, check=True, timeout=60)
            assert result.stdout.strip() == 'Incremental IR occurrence index: PASS', result.stdout
        print(f'{compiler}: exact/prefix/combined indexes and scalar escape checks stress=1,10 PASS', flush=True)
print('Incremental IR occurrence index differential: PASS')
