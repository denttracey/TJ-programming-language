#!/usr/bin/env python3
"""Check adjacent multiple-read scalar replacement and conservative fallback.

Every configuration is compiled with both local-root optimizations and stack
boxes enabled, with aggregate replacement toggled independently. The IR site
assertions ensure tests cannot pass simply because the optimization is ignored.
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
COMPILERS = sys.argv[1:] or ['./tjc', './tjc-stage2-rebuilt']
POSITIVE = {'two': 2, 'repeatIndex': 2, 'textPair': 2, 'loopPair': 2, 'twoArrays': 4, 'chainedReads': 2, 'chainedText': 2}
NEGATIVE = ('mutation', 'dynamic', 'splitBranch', 'badIndex', 'retainAfter', 'aliasEscape', 'chainedEscape')
EXPECTED = '82\n84\n82\nMultiple array reads: PASS'


def run(args, env=BASE):
    return subprocess.run([str(a) for a in args], env=env, check=True,
                          capture_output=True, text=True, timeout=180)


with tempfile.TemporaryDirectory(prefix='tj-multiple-reads-') as d:
    ir = pathlib.Path(d) / 'fixture.ll'
    exe = pathlib.Path(d) / 'fixture'
    for compiler in COMPILERS:
        for mode in ('0', '1'):
            env = dict(BASE, TJ_PRECISE_ROOTS='1', TJ_ROOT_LIVENESS='1',
                       TJ_STACK_BOXES='1', TJ_SCALAR_REPLACE=mode)
            run([compiler, 'emit-ir', 'examples/native_multiple_reads_test.tj', '-o', ir], env)
            text = ir.read_text()
            bodies = dict(re.findall(r'define [^\n]*@tj_fn_(\w+)\([^\n]*\) \{\n(.*?)\n\}', text, re.S))
            total = 0
            for name, reads in POSITIVE.items():
                count = len(re.findall(r'(?m)^  %tj\.sroa\.v\d+ = getelementptr', bodies[name]))
                assert count == (reads if mode == '1' else 0), (compiler, mode, name, count)
                assert ('call ptr @tj_array_fixed(' in bodies[name]) == (mode == '0'), name
                total += count
            for name in NEGATIVE:
                assert '%tj.sroa.' not in bodies[name], name
                assert 'call ptr @tj_array_fixed(' in bodies[name], name
            run(['sh', 'dist/scripts/link-native.sh', 'runtime/tj_runtime.c', ir, exe, '-O3'])
            for stress in ('1', '10'):
                result = run([exe], dict(BASE, TJ_REQUIRE_GC='1', TJ_GC_STRESS_EVERY=stress))
                assert result.stdout.strip() == EXPECTED, (compiler, mode, result.stdout, result.stderr)
            print(f'{compiler} scalar={mode} replaced_reads={total} stress=1,10: PASS', flush=True)
print('Multiple array reads differential: PASS')
