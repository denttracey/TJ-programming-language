#!/usr/bin/env python3
"""Check current strict array lowering and mutation semantics under forced GC."""
import itertools
import os
import pathlib
import re
import subprocess
import sys
import tempfile

os.chdir(pathlib.Path(__file__).resolve().parents[1])
BASE = {k: v for k, v in os.environ.items() if k in ("TJ_CACHE_DIR", "TJ_BUILD_SCRIPTS_ROOT") or not k.startswith('TJ_')}
COMPILERS = sys.argv[1:] or ['./tjc', './tjc-stage2-rebuilt']
SITES = {'mutate': (2, 1), 'overwrite': (2, 2), 'aliasMutate': (2, 1),
         'loopMutate': (2, 1), 'computedWrite': (2, 1), 'dynamicWrite': (2, 1),
         'badWrite': (2, 1), 'stringWrite': (2, 1), 'branchWrite': (2, 1),
         'escapeWrite': (0, 1)}
STACK_CHECKS = ('dynamicWrite', 'badWrite', 'branchWrite')
# The only non-proven accesses are a variable subscript and the literal 8
# into a two-element array. All other fixed stack indices are in range.
STACK_GUARDS = {'dynamicWrite': 1, 'badWrite': 1}
# The strict private-object pass can eliminate nonescaping arrays locally or
# promote checked accesses to stack slots. Loop-local and escaping arrays
# retain storage; raw private entry arrays now use the same checked
# stack representation as the boxed-array private-object proof.
HEAP_RETAINED = ('loopMutate', 'escapeWrite')


def run(args, env=BASE):
    return subprocess.run([str(a) for a in args], env=env, check=True,
                          capture_output=True, text=True, timeout=180)


def calls(body, function):
    return len(re.findall(r'\bcall [^\n]*@' + function + r'\(', body))


def check_retained(body, constructor, setter, getter, reads, writes, context):
    assert calls(body, constructor) == 1, (context, constructor, body)
    assert calls(body, setter) == writes, (context, setter, body)
    assert calls(body, getter) == reads, (context, getter, body)
    # Retained operations must not silently bypass error propagation.
    assert calls(body, 'tj_has_error') >= 1 + reads + writes, (context, body)


with tempfile.TemporaryDirectory(prefix='tj-array-mutation-') as d:
    ir, exe = pathlib.Path(d)/'fixture.ll', pathlib.Path(d)/'fixture'
    for compiler in COMPILERS:
        for roots, profile, raw in itertools.product(('0', '1'), ('-O0', '-O3'), ('0', '1')):
            env = dict(BASE, TJ_PRECISE_ROOTS=roots, TJ_ROOT_LIVENESS=roots,
                       TJ_COMPILER_BACKEND='strict', TJ_COMPILER_UNBOXED_ARRAYS=raw,
                       TJ_COMPILER_RAW_REF_INDEX=raw)
            run([compiler, 'emit-ir', 'examples/native_array_mutation_test.tj', profile, '-o', ir], env)
            bodies = dict(re.findall(r'define [^\n]*@tj_fn_(\w+)\([^\n]*\) \{\n(.*?)\n\}', ir.read_text(), re.S))
            for name, (reads, writes) in SITES.items():
                body = bodies[name]
                context = (compiler, roots, profile, raw, name)
                reference = name == 'stringWrite'
                if profile == '-O3' and (reference or name not in HEAP_RETAINED):
                    # No heap array or generic/raw array accesses may survive.
                    assert not re.search(r'\bcall [^\n]*@tj_(?:array_(?:\w+_)?fixed|(?:parallel_)?(?:setindex|index(?:_int)?)|array_(?:set|index)_\w+_raw)\(', body), (context, body)
                    if not reference and (raw == '1' or name in STACK_CHECKS):
                        assert re.search(r'alloca \[3 x i64\]', body), (context, body)
                        guards = STACK_GUARDS.get(name, 0)
                        assert calls(body, 'tj_check_array_bounds') == guards, (context, body)
                        assert calls(body, 'tj_has_error') >= guards, (context, body)
                    continue
                if raw == '1' and not reference:
                    check_retained(body, 'tj_array_int_fixed', 'tj_array_set_int_raw',
                                   'tj_array_index_int_raw', reads, writes, context)
                    assert not calls(body, 'tj_array_fixed') and not calls(body, 'tj_setindex'), (context, body)
                elif raw == '1':
                    check_retained(body, 'tj_array_fixed', 'tj_array_set_ref_raw',
                                   'tj_array_index_ref_raw', reads, writes, context)
                else:
                    check_retained(body, 'tj_array_fixed', 'tj_setindex',
                                   'tj_index' if reference else 'tj_index_int', reads, writes, context)
            run(['sh', 'dist/scripts/link-native.sh', 'runtime/tj_runtime.c', ir, exe, '-O3'])
            for gc, stress in itertools.product(('full', 'generational'), ('1', '10')):
                result = run([exe], dict(BASE, TJ_REQUIRE_GC='1', TJ_GC_MODE=gc, TJ_GC_STRESS_EVERY=stress))
                assert result.stdout.strip() == 'Private array mutation: PASS', (compiler, roots, profile, raw, gc, result.stdout)
            print(f'{compiler} roots={roots} {profile} raw={raw} both GC modes stress=1,10 PASS', flush=True)
print('Private array mutation differential: PASS')
