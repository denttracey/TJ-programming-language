#!/usr/bin/env python3
"""Assert controlled-write IR sites and compare outputs under forced GC."""
import os
import pathlib
import re
import subprocess
import sys
import tempfile

os.chdir(pathlib.Path(__file__).resolve().parents[1])
BASE = {k: v for k, v in os.environ.items() if k in ("TJ_CACHE_DIR", "TJ_BUILD_SCRIPTS_ROOT") or not k.startswith('TJ_')}
COMPILERS = sys.argv[1:] or ['./tjc', './tjc-stage2-rebuilt']
POSITIVE = {'mutate': (2, 1), 'overwrite': (2, 2), 'aliasMutate': (2, 1), 'loopMutate': (2, 1), 'computedWrite': (2, 1)}
NEGATIVE = ('dynamicWrite', 'badWrite', 'stringWrite', 'branchWrite', 'escapeWrite')


def run(args, env=BASE):
    return subprocess.run([str(a) for a in args], env=env, check=True,
                          capture_output=True, text=True, timeout=180)


with tempfile.TemporaryDirectory(prefix='tj-array-mutation-') as d:
    ir, exe = pathlib.Path(d)/'fixture.ll', pathlib.Path(d)/'fixture'
    for compiler in COMPILERS:
        for roots in ('0', '1'):
            for mode in ('0', '1'):
                env = dict(BASE, TJ_PRECISE_ROOTS=roots, TJ_ROOT_LIVENESS=roots,
                           TJ_STACK_BOXES='1', TJ_SCALAR_REPLACE=mode, TJ_UNIFIED_RUNTIME='1')
                run([compiler, 'emit-ir', 'examples/native_array_mutation_test.tj', '-o', ir], env)
                bodies = dict(re.findall(r'define [^\n]*@tj_fn_(\w+)\([^\n]*\) \{\n(.*?)\n\}', ir.read_text(), re.S))
                for name, (reads, writes) in POSITIVE.items():
                    body = bodies[name]
                    count = len(re.findall(r'(?m)^  %tj\.sroa\.v\d+ = getelementptr', body))
                    stores = len(re.findall(r'(?m)^  store ptr %v\d+, ptr %tj\.sroa\.v\d+$', body))
                    assert count == (reads+writes if mode == '1' else 0), (compiler, roots, mode, name, count)
                    assert stores == (writes if mode == '1' else 0), (compiler, roots, mode, name, stores)
                    assert ('call ptr @tj_array_fixed(' in body) == (mode == '0'), (compiler, name)
                    assert bool(re.search(r'call ptr @tj_(?:parallel_)?setindex\(', body)) == (mode == '0'), (compiler, name)
                for name in NEGATIVE:
                    body = bodies[name]
                    assert '%tj.sroa.' not in body and 'call ptr @tj_array_fixed(' in body, (compiler, name)
                run(['sh', 'dist/scripts/link-native.sh', 'runtime/tj_runtime.c', ir, exe, '-O3'])
                for stress in ('1', '10'):
                    result = run([exe], dict(BASE, TJ_REQUIRE_GC='1', TJ_GC_STRESS_EVERY=stress))
                    assert result.stdout.strip() == 'Private array mutation: PASS', (compiler, roots, mode, result.stdout)
                print(f'{compiler} roots={roots} scalar={mode} stress=1,10 PASS', flush=True)
print('Private array mutation differential: PASS')
