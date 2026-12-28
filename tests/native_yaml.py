#!/usr/bin/env python3
"""Native YAML library: both compiler implementations, main profiles and GC modes."""
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BASE = {k:v for k,v in os.environ.items() if k in ("TJ_CACHE_DIR", "TJ_BUILD_SCRIPTS_ROOT") or not k.startswith('TJ_')}
BASE.update(TJ_PATH=str(ROOT), TJ_COMPILER_WORKERS='1')

def run(args, env=BASE):
    r = subprocess.run([str(x) for x in args], cwd=ROOT, env=env,
                       capture_output=True, text=True, timeout=180)
    if r.returncode:
        raise RuntimeError((args, r.returncode, r.stdout, r.stderr))
    return r

def main():
    compilers = [Path(c).resolve(strict=True) for c in sys.argv[1:] or ['./tjc', './tjc-stage2-rebuilt']]
    with tempfile.TemporaryDirectory(prefix='tj-yaml-') as tmp:
        d = Path(tmp)
        for c in compilers:
            exe = d/'yaml-test'
            for profile in ('-O0','-O1','-O2','-O3','-Os'):
                run([c, 'build', 'examples/yaml_test.tj', profile, '-o', exe])
                for mode in ('full','generational'):
                    r = run([exe], dict(BASE, TJ_GC_MODE=mode, TJ_GC_STRESS_EVERY='1', TJ_REQUIRE_GC='1'))
                    assert r.stdout == 'YAML PASS\n', (c, profile, mode, r.stdout, r.stderr)
            ir = d/'hello.ll'
            run([c,'emit-ir','examples/hello.tj','-o',ir])
            assert 'yaml' not in ir.read_text(), (c, 'unexpected YAML in hello IR')
            print(f'{c}: 10 YAML profile/GC executions; import isolation PASS', flush=True)
    print('Native YAML qualification: PASS', flush=True)

if __name__ == '__main__':
    main()
