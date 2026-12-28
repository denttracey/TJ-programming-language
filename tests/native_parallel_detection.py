#!/usr/bin/env python3
"""LLVM spellings in string data must not turn on the parallel runtime."""
import os, pathlib, subprocess, sys, tempfile
ROOT = pathlib.Path(__file__).resolve().parents[1]
os.chdir(ROOT)
BASE = {k: v for k, v in os.environ.items() if k in ("TJ_CACHE_DIR", "TJ_BUILD_SCRIPTS_ROOT") or not k.startswith('TJ_')}
COMPILERS = sys.argv[1:] or ['./tjc', './tjc-stage2-rebuilt']
for compiler in COMPILERS:
    with tempfile.TemporaryDirectory(prefix='tj-parallel-detection-') as d:
        ir = pathlib.Path(d) / 'test.ll'
        exe = pathlib.Path(d) / 'test'
        for source, force, expected in (
            ('native_parallel_detection_test', '0', False),
            ('native_parallel_detection_test', '1', True),
            ('native_tasks_test', '0', True),
        ):
            env = dict(BASE, TJ_UNIFIED_RUNTIME=force, TJ_PRECISE_ROOTS='1',
                       TJ_ROOT_LIVENESS='1', TJ_STACK_BOXES='1', TJ_SCALAR_REPLACE='1')
            subprocess.run([compiler, 'emit-ir', f'examples/{source}.tj', '-o', str(ir)],
                           env=env, check=True, timeout=180)
            assert ('\n  call void @tj_parallel_enable()\n' in ir.read_text()) == expected
            subprocess.run(['sh', 'dist/scripts/link-native.sh', 'runtime/tj_runtime.c', str(ir), str(exe), '-O3'],
                           env=BASE, check=True, timeout=180)
            result = subprocess.run([str(exe)], env=dict(BASE, TJ_REQUIRE_GC='1', TJ_GC_STRESS_EVERY='1'),
                                    capture_output=True, text=True, check=True, timeout=60)
            if source == 'native_parallel_detection_test':
                assert result.stdout.strip() == 'call ptr @tj_task_spawn(\ncall ptr @tj_sync_'
            print(f'{compiler}: {source} unified={force} parallel={expected}: PASS', flush=True)
print('Parallel runtime detection: PASS')
