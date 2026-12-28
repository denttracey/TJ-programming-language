#!/usr/bin/env python3
"""Typed call graph, SCCs, field paths, ownership and runtime parity."""
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

os.chdir(Path(__file__).resolve().parents[1])
BASE = {k: v for k, v in os.environ.items() if k in ("TJ_CACHE_DIR", "TJ_BUILD_SCRIPTS_ROOT") or not k.startswith('TJ_')}
COMPILERS = sys.argv[1:] or ['./tjc', './tjc-stage2-rebuilt']
SOURCE = 'examples/native_structured_effects_test.tj'
EXPECTED = {
    ('effectRead', 0): ('x', '', False, ''),
    ('effectWrite', 0): ('y', 'y', False, ''),
    ('effectRecursiveA', 0): ('x', '', False, ''),
    ('effectRecursiveB', 0): ('x', '', False, ''),
    ('effectIdentity', 0): ('', '', False, '-'),
    ('effectIdentityA', 0): ('', '', False, '-'),
    ('effectIdentityB', 0): ('', '', False, '-'),
    ('effectAliasRead', 0): ('y', '', False, ''),
    ('effectRecursiveAlias', 0): ('x', '', False, ''),
    ('effectChild', 0): ('first', '', False, 'first'),
    ('effectChildWrite', 0): ('first', 'first', False, ''),
    ('effectChoose', 0): ('first,second', '', False, '*'),
    ('effectRetain', 0): ('first', 'first', False, ''),
    ('effectRetain', 1): ('*', '*', True, ''),
    ('effectReadArray', 0): ('*', '', False, ''),
    ('effectOpaqueA', 0): ('*', '*', True, ''),
    ('effectOpaqueB', 0): ('*', '*', True, ''),
}
RECURSIVE = [frozenset(('effectRecursiveA', 'effectRecursiveB')),
             frozenset(('effectIdentityA', 'effectIdentityB')),
             frozenset(('effectOpaqueA', 'effectOpaqueB'))]
SCHEDULERS = [dict(TJ_ENABLE_FIBERS='1', TJ_POOL_INITIAL_WORKERS='4'),
              dict(TJ_ENABLE_FIBERS='1', TJ_POOL_INITIAL_WORKERS='1', TJ_DISABLE_TLAB='1'),
              dict(TJ_ENABLE_FIBERS='0', TJ_DISABLE_TLAB='1')]

def run(args, env=BASE):
    p = subprocess.run([str(a) for a in args], env=env, capture_output=True, text=True, timeout=180)
    if p.returncode:
        raise RuntimeError(f'{args}: {p.returncode}\n{p.stdout}\n{p.stderr}')
    return p

count = 0
with tempfile.TemporaryDirectory(prefix='tj-effects-') as d:
    d = Path(d)
    for compiler in COMPILERS:
        for opt in ('-O0', '-O1', '-O2', '-O3', '-Os'):
            ir, plain, exe = d/'effect.ll', d/'plain.ll', d/'effect'
            report = run([compiler, 'emit-ir', SOURCE, opt, '-o', ir], dict(BASE, TJ_STRUCTURED_SUMMARIES='1')).stderr
            run([compiler, 'emit-ir', SOURCE, opt, '-o', plain])
            assert ir.read_bytes() == plain.read_bytes(), (compiler, opt, 'diagnostics changed IR')
            facts = {}
            for name, p, reads, writes, retain, returned in re.findall(r'^TJ effects param: (\w+) (\d+) reads=(\S*) writes=(\S*) retain=(true|false) return=(\S*)$', report, re.M):
                facts[name, int(p)] = (reads, writes, retain == 'true', returned)
            groups = [frozenset(x.split(',')) for x in re.findall(r'^TJ effects SCC: (\S+)$', report, re.M)]
            if opt in ('-O2', '-O3', '-Os'):
                for key, expected in EXPECTED.items():
                    assert facts.get(key) == expected, (compiler, opt, key, facts.get(key), expected)
                for group in RECURSIVE:
                    assert group in groups, (compiler, opt, group)
                assert 'TJ effects function: effectOpaqueA opaque=true' in report
                assert 'TJ effects function: effectOpaqueB opaque=true' in report
                assert 'TJ effects function: effectRecursiveA opaque=false' in report
                assert 'TJ effects call: effectChildWrite -> effectChild' in report
                assert 'TJ effects call: effectChildWrite -> effectWrite' in report
                assert 'TJ effects function: effectOpaque opaque=' not in report, 'opaque fixture did not use reference path'
                bodies = dict(re.findall(r'define [^\n]*@tj_fn_(\w+)\([^\n]*\) \{\n(.*?)\n\}', ir.read_text(), re.S))
                for name, _ in EXPECTED:
                    # Direct identity may have no new value IDs, but must have structured roots.
                    assert '%sir.' in bodies[name], (compiler, opt, name, 'expected structured IR')
            else:
                assert not facts and not groups, (compiler, opt, 'unexpected structured report')
            run(['sh', 'dist/scripts/link-native.sh', 'runtime/tj_runtime.c', ir, exe, opt])
            for sched in SCHEDULERS:
                for stress in ('1', '10'):
                    result = run([exe], dict(BASE, TJ_REQUIRE_GC='1', TJ_GC_STRESS_EVERY=stress, **sched))
                    assert result.stdout.strip() == '9\nStructured effects: PASS', (compiler, opt, result.stdout)
                    count += 1
            print(f'{compiler} {opt}: typed SCC/effects, diagnostic parity, 6 GC/task executions PASS', flush=True)
print(f'Structured interprocedural effects matrix: PASS ({count} executions)')
