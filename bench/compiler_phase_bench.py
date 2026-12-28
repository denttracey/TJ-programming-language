#!/usr/bin/env python3
"""Measure compiler IR emission, not application execution or Clang linking.

Run from either platform with the same input, compiler build and flag modes.
Phase traces are available in the indexed self-hosted compiler; Stage 0 and
older binaries may report only wall time. Trace output is diagnostic and the
compiler's output must remain deterministic across repeated trials.
"""
import argparse
import hashlib
import os
import pathlib
import re
import statistics
import subprocess
import tempfile
import time

ROOT = pathlib.Path(__file__).resolve().parents[1]
MODES = {
    'baseline': {},
    'scalar-off': {'TJ_DISABLE_NATIVE_OPT': '1'},
    'roots': {'TJ_PRECISE_ROOTS': '1'},
    'liveness': {'TJ_PRECISE_ROOTS': '1', 'TJ_ROOT_LIVENESS': '1'},
    'stack': {'TJ_STACK_BOXES': '1'},
    'aggregate': {'TJ_SCALAR_REPLACE': '1'},
    'all': {'TJ_PRECISE_ROOTS': '1', 'TJ_ROOT_LIVENESS': '1',
            'TJ_STACK_BOXES': '1', 'TJ_SCALAR_REPLACE': '1'},
}
PHASES = ('load/parse', 'check', 'IR instructions')

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--compiler', action='append', help='repeat for each compiler')
    parser.add_argument('--source', default='selfhost/compiler_driver.tj')
    parser.add_argument('--mode', choices=MODES, action='append', help='repeat for each mode')
    parser.add_argument('--trials', type=int, default=1)
    parser.add_argument('--timeout', type=float, default=300)
    parser.add_argument('--pass-trace', action='store_true', help='collect per-function optimizer pass totals; adds overhead')
    args = parser.parse_args()
    if args.trials < 1 or args.timeout <= 0:
        parser.error('trials and timeout must be positive')
    os.chdir(ROOT)
    source = pathlib.Path(args.source).resolve(strict=True)
    compilers = [pathlib.Path(p).resolve(strict=True) for p in (args.compiler or ['./tjc-stage2-rebuilt'])]
    # Distinguish binaries in different source trees with the same basename.
    labels = {str(c): (str(c) if sum(x.name == c.name for x in compilers) > 1 else c.name) for c in compilers}
    modes = args.mode or ['baseline', 'all']
    base = {k: v for k, v in os.environ.items() if k in ("TJ_CACHE_DIR", "TJ_BUILD_SCRIPTS_ROOT") or not k.startswith('TJ_')};base['TJ_COMPILER_INTERNALS']='1'
    base['TJ_COMPILER_PHASE_TRACE'] = '1'
    if args.pass_trace:
        base['TJ_COMPILER_PASS_TRACE'] = '1'
    results = {(str(c), m): [] for c in compilers for m in modes}
    hashes = {}
    with tempfile.TemporaryDirectory(prefix='tj-compiler-bench-') as tmp:
        ir = pathlib.Path(tmp) / 'output.ll'
        for trial in range(args.trials):
            # Alternate order to reduce warm-cache/order bias.
            order = list(results)
            if trial % 2:
                order.reverse()
            for compiler, mode in order:
                if ir.exists():
                    ir.unlink()
                env = dict(base, **MODES[mode])
                start = time.perf_counter()
                try:
                    p = subprocess.run([compiler, 'emit-ir', str(source), '-o', str(ir)],
                                       env=env, capture_output=True, text=True,
                                       timeout=args.timeout, check=True)
                except (subprocess.TimeoutExpired, subprocess.CalledProcessError) as e:
                    print(f'{compiler} {mode} trial={trial + 1}: FAILED: {e}', flush=True)
                    if e.stderr:
                        print(e.stderr, flush=True)
                    raise
                elapsed = (time.perf_counter() - start) * 1000
                if not ir.is_file() or not ir.stat().st_size:
                    raise RuntimeError(f'{compiler} {mode}: no emitted IR')
                data = ir.read_bytes()
                digest = hashlib.sha256(data).hexdigest()
                key = compiler, mode
                if key in hashes and hashes[key] != digest:
                    raise RuntimeError(f'{compiler} {mode}: nondeterministic LLVM IR')
                hashes[key] = digest
                phase = dict((k, int(v)) for k, v in re.findall(r'TJ compiler phase: (.*?) ms=(\d+)', p.stderr))
                passes = {}
                for name, ms in re.findall(r'TJ pass (\w+) ms=(\d+)', p.stderr):
                    passes[name] = passes.get(name, 0) + int(ms)
                results[key].append((elapsed, phase, passes))
                phase_text = ' '.join(f'{k}={phase[k]}ms' for k in PHASES if k in phase)
                print(f'{labels[compiler]} {mode} trial={trial+1}: {elapsed:.1f}ms {phase_text} ir_bytes={len(data)} sha256={digest}', flush=True)
                if passes:
                    print('  pass totals: ' + ' '.join(f'{k}={v}ms' for k, v in passes.items()), flush=True)
    for (compiler, mode), rows in results.items():
        print(f'{labels[compiler]} {mode}: median {statistics.median(r[0] for r in rows):.1f}ms ({len(rows)} trials)', flush=True)
    print('Compiler phase benchmark: PASS')

if __name__ == '__main__':
    main()
