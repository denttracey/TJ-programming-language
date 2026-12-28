#!/usr/bin/env python3
"""Verify exact call arguments, conservative fallbacks, and runtime parity."""
import os
import pathlib
import re
import subprocess
import sys
import tempfile

os.chdir(pathlib.Path(__file__).resolve().parents[1])
BASE = {k: v for k, v in os.environ.items() if k in ("TJ_CACHE_DIR", "TJ_BUILD_SCRIPTS_ROOT") or not k.startswith('TJ_')}
# Diagnostic ablation: opt out of the CLI's default strict gate selection.
BASE['TJ_COMPILER_BACKEND']='reference'
# Reference-only historical optimization ablation; retained backend checks live in
# native_global_alias_edges.py and native_retirement_qualification.py.
COMPILERS = sys.argv[1:] or ['./tjc']
POSITIVE = {'callInt': 'int', 'callForward': 'int', 'callFloat': 'float',
            'callBool': 'bool', 'callFresh': 'int', 'callLookup': 'int', 'callDeep': 'int', 'callCycle': 'int', 'callRecursive': 'int', 'callAlias': 'int'}
NEGATIVE = ('callRetain', 'callUnknown', 'callUnsafeRecursive', 'callAliasRetain', 'callReturned',
            'callPublish', 'callString', 'callLookupAlias')
# All three schedulers, including both TLAB modes and one parallel-GC mode.
SCHEDULERS = {
    'fiber4': {'TJ_ENABLE_FIBERS': '1', 'TJ_POOL_INITIAL_WORKERS': '4'},
    'fiber1-noTLAB': {'TJ_ENABLE_FIBERS': '1', 'TJ_POOL_INITIAL_WORKERS': '1', 'TJ_DISABLE_TLAB': '1'},
    'pthread-noTLAB': {'TJ_ENABLE_FIBERS': '0', 'TJ_DISABLE_TLAB': '1', 'TJ_GC_WORKERS': '2', 'TJ_GC_PARALLEL_MIN_OBJECTS': '1'},
}
CONFIGS = [(r, e, '1', '0') for r in ('0', '1') for e in ('0', '1')]
CONFIGS += [('1', '1', '0', '0'), ('1', '1', '1', '1')]


def run(args, env=BASE):
    try:
        return subprocess.run([str(a) for a in args], env=env, check=True,
                              capture_output=True, text=True, timeout=180)
    except subprocess.CalledProcessError as error:
        print(error.stdout, error.stderr, file=sys.stderr)
        raise


def check_ir(text, enabled):
    bodies = dict(re.findall(r'define [^\n]*@tj_fn_(\w+)\([^\n]*\) \{\n(.*?)\n\}', text, re.S))
    for name, kind in POSITIVE.items():
        body = bodies[name]
        assert body.count('call void @tj_scalar_stack_') == int(enabled), name
        assert body.count('call ptr @tj_' + kind + '(') == int(not enabled), name
    for name in NEGATIVE:
        body = bodies[name]
        assert 'call void @tj_scalar_stack_' not in body, name
        assert ('call ptr @tj_string(' if name == 'callString' else 'call ptr @tj_int(') in body, name
    body = bodies['callMixed']
    first, second = re.search(r'@tj_fn_mixed\(ptr (%v\d+), ptr (%v\d+)\)', body).groups()
    assert first + ' = call ptr @tj_int(' in body, 'escaping parameter was promoted'
    if enabled:
        assert 'call void @tj_scalar_stack_int(ptr ' + second + ',' in body
        assert body.count('call void @tj_scalar_stack_') == 1
    else:
        assert second + ' = call ptr @tj_int(' in body
        assert 'call void @tj_scalar_stack_' not in body


count = 0
with tempfile.TemporaryDirectory(prefix='tj-escape-summaries-') as d:
    ir, exe = pathlib.Path(d)/'fixture.ll', pathlib.Path(d)/'fixture'
    for compiler in COMPILERS:
        for roots, escape, stack, disabled in CONFIGS:
            env = dict(BASE, TJ_PRECISE_ROOTS=roots, TJ_ROOT_LIVENESS=roots,
                       TJ_STACK_BOXES=stack, TJ_SCALAR_REPLACE='1', TJ_UNIFIED_RUNTIME='1',
                       TJ_INTERPROCEDURAL_ESCAPE=escape, TJ_DISABLE_NATIVE_OPT=disabled)
            run([compiler, 'emit-ir', 'examples/native_escape_summary_test.tj', '-o', ir], env)
            enabled = escape == '1' and stack == '1' and disabled == '0'
            check_ir(ir.read_text(), enabled)
            run(['sh', 'dist/scripts/link-native.sh', 'runtime/tj_runtime.c', ir, exe, '-O3'])
            # The two disable guards need one execution; the full matrix
            # exercises three schedulers and two forced-GC intervals.
            schedulers = SCHEDULERS if stack == '1' and disabled == '0' else {'fiber4': SCHEDULERS['fiber4']}
            stresses = ('1', '10') if stack == '1' and disabled == '0' else ('1',)
            for label, runtime_env in schedulers.items():
                for stress in stresses:
                    result = run([exe], dict(BASE, TJ_REQUIRE_GC='1', TJ_GC_STRESS_EVERY=stress, **runtime_env))
                    assert result.stdout.strip() == 'Interprocedural scalar escape: PASS', (compiler, label, result.stdout)
                    count += 1
            print(f'{compiler} roots={roots} escape={escape} stack={stack} disable_opt={disabled}: IR and runtime PASS', flush=True)
print(f'Interprocedural escape differential: PASS ({count} executions)')
