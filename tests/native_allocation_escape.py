#!/usr/bin/env python3
"""Check that both allocation passes really fire, and unsafe candidates stay heap."""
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
FIXTURES = {
    'native_stack_boxes_test': '69500 40 99 123 17 23 29',
    'native_aggregate_replace_test': 'Native allocation escape and aggregate replacement: PASS',
}
POSITIVE = ('pickDirect', 'pickChain', 'pickText', 'pickFloat', 'pickBool')
NEGATIVE = ('retainedArray', 'multiUse', 'mutate', 'throughCall', 'nestedEscape',
            'outOfRange', 'dynamicIndex', 'publish')


def run(args, env=BASE):
    return subprocess.run([str(a) for a in args], env=env, check=True,
                          capture_output=True, text=True, timeout=180)


def functions(ir):
    return dict(re.findall(r'define [^\n]*@tj_fn_(\w+)\([^\n]*\) \{\n(.*?)\n\}', ir, re.S))


with tempfile.TemporaryDirectory(prefix='tj-allocation-escape-') as d:
    ir = pathlib.Path(d) / 'fixture.ll'
    exe = pathlib.Path(d) / 'fixture'
    for compiler in COMPILERS:
        for fixture, expected in FIXTURES.items():
            source = f'examples/{fixture}.tj'
            for stack, scalar in (('0', '0'), ('1', '0'), ('0', '1'), ('1', '1')):
                env = dict(BASE, TJ_PRECISE_ROOTS='1', TJ_ROOT_LIVENESS='1',
                           TJ_STACK_BOXES=stack, TJ_SCALAR_REPLACE=scalar)
                run([compiler, 'emit-ir', source, '-o', ir], env)
                text = ir.read_text()
                bodies = functions(text)
                boxes = text.count('call void @tj_scalar_stack_')
                sroa = len(re.findall(r'(?m)^  %tj\.sroa\.v\d+ = getelementptr', text))
                assert bool(boxes) == (stack == '1'), (compiler, fixture, stack, boxes)
                if fixture == 'native_stack_boxes_test':
                    assert sroa == 0
                    if stack == '1':
                        for kind in ('int', 'float', 'bool'):
                            assert f'call void @tj_scalar_stack_{kind}(' in text
                        for name in ('retain', 'escape'):
                            assert 'call void @tj_scalar_stack_' not in bodies[name]
                else:
                    assert sroa == (len(POSITIVE) if scalar == '1' else 0)
                    for name in POSITIVE:
                        assert ('%tj.sroa.' in bodies[name]) == (scalar == '1'), name
                        assert ('call ptr @tj_array_fixed(' in bodies[name]) == (scalar == '0'), name
                    for name in NEGATIVE:
                        assert '%tj.sroa.' not in bodies[name], name
                        assert 'call ptr @tj_array_fixed(' in bodies[name], name
                run(['sh', 'dist/scripts/link-native.sh', 'runtime/tj_runtime.c', ir, exe, '-O3'])
                for stress in ('1', '10'):
                    result = run([exe], dict(BASE, TJ_REQUIRE_GC='1', TJ_GC_STRESS_EVERY=stress))
                    assert result.stdout.strip() == expected, (compiler, fixture, result.stdout, result.stderr)
                print(f'{compiler} {fixture} stack={stack} scalar={scalar} stack_sites={boxes} replaced_arrays={sroa} stress=1,10: PASS', flush=True)
            # Global disable must take precedence over both new options.
            run([compiler, 'emit-ir', source, '-o', ir], dict(env, TJ_DISABLE_NATIVE_OPT='1'))
            text = ir.read_text()
            assert 'call void @tj_scalar_stack_' not in text and '%tj.sroa.' not in text
            print(f'{compiler} {fixture}: global disable precedence PASS', flush=True)
print('Allocation escape differential: PASS')
