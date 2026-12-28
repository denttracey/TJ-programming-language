#!/usr/bin/env python3
"""Reference-generator typed map lookup regression: missing keys require explicit presence checks."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile

os.chdir(Path(__file__).resolve().parents[1])
base = {k: v for k, v in os.environ.items() if k in ("TJ_CACHE_DIR", "TJ_BUILD_SCRIPTS_ROOT") or not k.startswith('TJ_')}
compilers = sys.argv[1:] or ['./tjc', './tjc-stage2-rebuilt']
source = 'examples/native_typed_index_fallback_test.tj'
count = 0
with tempfile.TemporaryDirectory(prefix='tj-typed-index-') as tmp:
    exe = Path(tmp) / 'graph'
    for compiler in compilers:
        for opt in ('-O0', '-O1', '-O2', '-O3', '-Os'):
            subprocess.run([compiler, 'build', source, opt, '-o', str(exe)], env=base, check=True, capture_output=True, timeout=180)
            for stress in ('1', '10'):
                result = subprocess.run([str(exe)], env=dict(base, TJ_REQUIRE_GC='1', TJ_GC_STRESS_EVERY=stress), check=True, capture_output=True, text=True, timeout=180)
                assert result.stdout.strip() == '1 1 1', (compiler, opt, stress, result.stdout)
                count += 1
            print(f'{compiler} {opt}: typed index fallback PASS', flush=True)
print(f'Typed index fallback matrix: PASS ({count} executions)')
