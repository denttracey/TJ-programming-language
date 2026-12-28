#!/usr/bin/env python3
"""Focused strict regression: previously rejected source entries, not full qualification."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
os.chdir(ROOT)
BASE = {k: v for k, v in os.environ.items() if k in ("TJ_CACHE_DIR", "TJ_BUILD_SCRIPTS_ROOT") or not k.startswith('TJ_')}
BASE.update(TJ_PATH=str(ROOT), TJ_COMPILER_INTERNALS='1')
STRICT = dict(BASE, TJ_COMPILER_BACKEND='strict', TJ_COMPILER_WORKERS='1', TJ_COMPILER_FINAL_TRACE='1')
CASES = {
    'af_numeric_map_key_test': b'Numeric map keys: PASS\n',
    'native_escape_summary_test': b'Interprocedural scalar escape: PASS\n',
    'native_cancel_wait_test': b'Cancellation wakes blocked channel and preserves roots: PASS\n',
    'native_cancel_sync_test': b'Cancellation of send, mutex and join; resource reuse: PASS\n',
    'native_lightweight_tasks_test': b'1024 suspended lightweight tasks and GC roots: PASS\n',
    'af_unicode_iteration_test': '4 148823\n2048\né\n'.encode(),
    'language_control_test': b'true 42\nfinally f\nbad\nfinally f\nfinally g\n20 9 123\n1\ncleanup 1\ncleanup 2\n3\ncleanup 3\ncleanup 4\nmismatch cleanup\ncaught 17\nnew\ndone\nunicode STRASSE strasse \xc3\xa9cole \xc7\xb2abc\ntrue true true false\n\xc3\xa9 true true true\nbinary 21\nbytes index out of range\n97\n0\n29483\nexpected int in any\narray index out of range\nevaluation cleanup\nreturn evaluation\n2 3\ninner cleanup\nouter cleanup\n9\n',
}

def run(args, env, timeout=300):
    return subprocess.run([str(a) for a in args], env=env, capture_output=True, timeout=timeout)

def detail(result):
    return (result.stdout + result.stderr).decode(errors='replace')[-4000:]

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('compilers', nargs='+')
    parser.add_argument('--report-json', type=Path)
    parser.add_argument('--profiles', nargs='+', default=['O3'], choices=['O0', 'O1', 'O2', 'O3', 'Os'])
    parser.add_argument('--constructor-lifetimes',action='store_true')
    args = parser.parse_args()
    if args.constructor_lifetimes:
        STRICT.update({k:'1' for k in ('TJ_COMPILER_SCALAR_CONSTRUCTOR_IR','TJ_COMPILER_SCALAR_FIELD_IR','TJ_COMPILER_DIRECT_FIELDS','TJ_COMPILER_CLASS_NULL_REUSE','TJ_COMPILER_LOOP_ROOT_LIFETIME','TJ_COMPILER_CROSS_BLOCK_LIFETIME','TJ_COMPILER_PRIVATE_AGGREGATE_CALLS','TJ_COMPILER_NATIVE_AGGREGATE_ABI','TJ_COMPILER_NATIVE_AGGREGATE_REFS','TJ_COMPILER_NATIVE_AGGREGATE_MUTATION')})
    reports = []
    with tempfile.TemporaryDirectory(prefix='tj-strict-cfg-') as tmp:
        tmp = Path(tmp)
        for compiler in args.compilers:
            compiler = str(Path(compiler).resolve(strict=True))
            rows = []
            for profile in args.profiles:
                for case, expected in CASES.items():
                    ll = tmp / 'source.ll'
                    exe = tmp / 'program'
                    ll.unlink(missing_ok=True)
                    exe.unlink(missing_ok=True)
                    row = {'case': case, 'profile': profile, 'emission': False, 'link': False, 'runs': []}
                    rows.append(row)
                    try:
                        p = run([compiler, 'emit-ir', f'examples/{case}.tj', '-' + profile, '-o', ll], STRICT)
                        row['emission'] = (p.returncode == 0 and ll.is_file() and ll.stat().st_size > 0
                                           and 'text_imports=0 legacy_escape=0' in detail(p))
                        if not row['emission']:
                            row['diagnostic'] = detail(p)
                            continue
                        p = run(['sh', 'dist/scripts/link-native.sh', 'runtime/tj_runtime.c', ll, exe, '-' + profile], BASE)
                        row['link'] = p.returncode == 0 and exe.is_file()
                        if not row['link']:
                            row['diagnostic'] = detail(p)
                            continue
                        for mode, stress in [('full', '0'), ('generational', '0'), ('full', '10'), ('generational', '10')]:
                            try:
                                p = run([exe], dict(BASE, TJ_GC_MODE=mode, TJ_GC_STRESS_EVERY=stress, TJ_REQUIRE_GC='1'), timeout=120)
                                good = p.returncode == 0 and p.stdout == expected
                                row['runs'].append({'mode': mode, 'stress': stress, 'pass': good,
                                                    'diagnostic': '' if good else detail(p)})
                            except subprocess.TimeoutExpired:
                                row['runs'].append({'mode': mode, 'stress': stress, 'pass': False, 'diagnostic': 'timeout'})
                    except subprocess.TimeoutExpired:
                        row['diagnostic'] = 'compile/link timeout'
                    finally:
                        passed = row['emission'] and row['link'] and len(row['runs']) == 4 and all(r['pass'] for r in row['runs'])
                        row['pass'] = passed
                        print(f"{compiler} {profile} {case}: {'PASS' if passed else 'FAIL'}", flush=True)
            reports.append({'compiler': compiler, 'cases': rows})
    if args.report_json:
        args.report_json.write_text(json.dumps({'schema': 1, 'constructor_lifetimes': args.constructor_lifetimes, 'reports': reports}, indent=2) + '\n')
    return 0 if reports and all(r['pass'] for c in reports for r in c['cases']) else 1

if __name__ == '__main__':
    raise SystemExit(main())
