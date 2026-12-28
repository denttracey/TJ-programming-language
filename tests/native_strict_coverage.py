#!/usr/bin/env python3
"""Fail-closed strict emission audit of every shipped standalone entry point."""
import argparse
import concurrent.futures
import json
import os
from pathlib import Path
import subprocess
import tempfile

p = argparse.ArgumentParser(description=__doc__)
p.add_argument('compilers', nargs='*')
p.add_argument('--corpus-only', action='store_true', help='validate the corpus count without building or invoking a compiler')
p.add_argument('--report-json', type=Path)
p.add_argument('--constructor-lifetimes', action='store_true', help='enable all eight typed constructor, lifetime, private aggregate call and native ABI switches')
p.add_argument('--jobs', type=int, default=2)
p.add_argument('--profiles', nargs='+', choices=['O0','O1','O2','O3','Os'], default=['O3'])
p.add_argument('--expected-count', type=int, help='fail closed if the source corpus changed')
p.add_argument('--native-graph',action='store_true')
p.add_argument('--index-box-roots', action='store_true', help='qualify R33 experimental index, integer forwarding and root alias passes')
a = p.parse_args()
root = Path(__file__).resolve().parents[1]
os.chdir(root)
env = dict({k: v for k, v in os.environ.items() if k in ("TJ_CACHE_DIR", "TJ_BUILD_SCRIPTS_ROOT") or not k.startswith('TJ_')}, TJ_PATH=str(root), TJ_COMPILER_INTERNALS='1',
           TJ_COMPILER_BACKEND='strict', TJ_COMPILER_WORKERS='1', TJ_COMPILER_FINAL_TRACE='1')
if a.native_graph:
    env['TJ_COMPILER_R25_GRAPH']='1'
if a.index_box_roots:
    env.update({k:'1' for k in ('TJ_COMPILER_R25_GRAPH','TJ_COMPILER_PERSISTENT_INDEX',
                               'TJ_COMPILER_INT_BOX_FORWARD','TJ_COMPILER_ROOT_ALIAS_ELISION')})
if a.constructor_lifetimes:
    env.update({k:'1' for k in ('TJ_COMPILER_SCALAR_CONSTRUCTOR_IR','TJ_COMPILER_SCALAR_FIELD_IR','TJ_COMPILER_DIRECT_FIELDS','TJ_COMPILER_CLASS_NULL_REUSE','TJ_COMPILER_LOOP_ROOT_LIFETIME','TJ_COMPILER_CROSS_BLOCK_LIFETIME','TJ_COMPILER_PRIVATE_AGGREGATE_CALLS','TJ_COMPILER_NATIVE_AGGREGATE_ABI','TJ_COMPILER_NATIVE_AGGREGATE_REFS','TJ_COMPILER_NATIVE_AGGREGATE_MUTATION')})
entries = sorted(p for d in ('examples', 'lib', 'bench', 'tests') for p in Path(d).rglob('*.tj'))
entries += [Path('selfhost') / n for n in ('compiler_driver.tj', 'compiler_frontend.tj', 'checker_smoke.tj', 'llvm_smoke.tj', 'string_methods_smoke.tj')]

if a.expected_count is not None and len(entries) != a.expected_count:
    raise SystemExit(f'STRICT CORPUS: BLOCKED (expected {a.expected_count} entries, found {len(entries)})')

if a.corpus_only:
    if a.expected_count is None:
        p.error('--corpus-only requires --expected-count')
    print(f'STRICT CORPUS: {len(entries)} entries verified')
    raise SystemExit(0)
if not a.compilers:
    p.error('at least one compiler is required unless --corpus-only is used')
subprocess.run(['sh', 'selfhost/build.sh'], env=env, check=True)

def emit(item):
    compiler, profile, entry = item
    with tempfile.TemporaryDirectory() as d:
        out = Path(d) / 'module.ll'
        try:
            r = subprocess.run([compiler, 'emit-ir', str(entry), '-'+profile, '-o', str(out)], env=env, capture_output=True, text=True, timeout=300)
            trace = r.stderr + r.stdout
            retained = 'text_imports=0 legacy_escape=0' in trace
            ok = r.returncode == 0 and out.is_file() and out.stat().st_size > 0 and retained
            diagnostic = '' if ok else (('missing retained-path evidence\n' if r.returncode == 0 and not retained else '') + trace.strip()[-2000:])
            return {'entry': str(entry), 'pass': ok, 'diagnostic': diagnostic}
        except subprocess.TimeoutExpired:
            return {'entry': str(entry), 'pass': False, 'diagnostic': 'timeout'}

reports = []
for c in a.compilers:
    c = str(Path(c).resolve(strict=True))
    for profile in a.profiles:
        with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, a.jobs)) as pool:
            results = list(pool.map(emit, [(c, profile, e) for e in entries]))
        passed = sum(r['pass'] for r in results)
        for r in results:
            if not r['pass']:
                print(f"FAIL {c} {profile} {r['entry']}: {r['diagnostic']}", flush=True)
        print(f'{c} {profile}: {passed}/{len(entries)} strict source emissions passed', flush=True)
        reports.append({'compiler': c, 'profile': profile, 'passed': passed, 'total': len(entries), 'entries': results})
        if a.report_json:
            a.report_json.write_text(json.dumps({'schema': 1, 'native_graph': a.native_graph, 'constructor_lifetimes': a.constructor_lifetimes, 'reports': reports}, indent=2) + '\n')
if a.report_json:
    a.report_json.write_text(json.dumps({'schema': 1, 'native_graph': a.native_graph, 'constructor_lifetimes': a.constructor_lifetimes, 'reports': reports}, indent=2) + '\n')
if any(r['passed'] != r['total'] for r in reports):
    raise SystemExit('STRICT CORPUS: BLOCKED (unsupported or failed strict emission)')
print('STRICT CORPUS: PASS')
