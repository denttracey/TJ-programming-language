#!/usr/bin/env python3
"""Verify compiler certification, concurrent scalar activity and GC overlap."""
import os, pathlib, re, subprocess, sys, tempfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'examples/native_parallel_test.tj'

def run(*args, env=None):
    p = subprocess.run([str(a) for a in args], cwd=ROOT, env=env,
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                       text=True, timeout=90)
    if p.returncode:
        raise AssertionError(f'{args}: {p.returncode}\n{p.stdout}')
    return p.stdout

def body(ir, name):
    m = re.search(r'define i64 @tj_fn_' + name + r'\([^\n]*\) \{\n(.*?)\n\}', ir, re.S)
    assert m, f'missing {name}'
    return m.group(1)

for arg in sys.argv[1:]:
    compiler = pathlib.Path(arg).resolve()
    with tempfile.TemporaryDirectory(prefix='tj-parallel-') as tmp:
        irfile, exe = pathlib.Path(tmp)/'test.ll', pathlib.Path(tmp)/'test'
        run(compiler, 'emit-ir', SOURCE, '-o', irfile)
        ir = irfile.read_text()
        scalar = body(ir, 'scalarWork')
        assert '@tj_scalar_enter()' in scalar and '@tj_scalar_leave()' in scalar, scalar
        assert '@tj_gc_poll()' not in scalar and '@tj_bool(' not in scalar, scalar
        for name in ('managedWork', 'callsManaged'):
            block = body(ir, name)
            assert '@tj_gc_enter(' in block and '@tj_scalar_enter()' not in block, block
        run(compiler, 'build', SOURCE, '-o', exe)
        env = os.environ.copy()
        env.update(TJ_DISABLE_GC='0', TJ_REQUIRE_GC='1', TJ_GC_STRESS_EVERY='1', TJ_PARALLEL_TRACE='1')
        out = run(exe, env=env)
        peaks = [int(v) for v in re.findall(r'TJ scalar regions active=(\d+)', out)]
        assert peaks and max(peaks) >= 2, out
        assert 'TJ scalar GC overlap active=' in out, out
        assert 'Native parallel scalar regions and managed GC: PASS' in out, out
        print(f'{compiler}: max active scalar regions={max(peaks)}, forced GC overlap, checksum, managed fallback: PASS')
