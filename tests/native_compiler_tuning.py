#!/usr/bin/env python3
"""Check parser sentinel isolation and stable native output; no timing gate."""
import os, pathlib, subprocess, sys, tempfile
ROOT = pathlib.Path(__file__).resolve().parents[1]
os.chdir(ROOT)
# Isolate tuning switches while retaining a deterministic module search root.
BASE = {k:v for k,v in os.environ.items() if k in ("TJ_CACHE_DIR", "TJ_BUILD_SCRIPTS_ROOT") or not k.startswith('TJ_')}
BASE['TJ_PATH'] = str(ROOT)
FIXTURES = ['examples/architecture_iii_generics_test.tj', 'examples/af_nested_statement_test.tj', 'examples/native_escape_summary_test.tj', 'examples/yaml_config_demo.tj']
with tempfile.TemporaryDirectory(prefix='tj-tuning-') as t:
    a, b = pathlib.Path(t)/'a.ll', pathlib.Path(t)/'b.ll'
    for compiler in sys.argv[1:] or ['./tjc','./tjc-stage2-rebuilt']:
        for src in FIXTURES:
            for flag in ('-O0','-O3'):
                for output, reuse in ((a,'1'),(b,'0')):
                    result = subprocess.run([compiler,'emit-ir',src,flag,'-o',str(output)],env=dict(BASE,TJ_COMPILER_EMPTY_VECTORS=reuse),capture_output=True,text=True,timeout=180)
                    if result.returncode:
                        print(f'{compiler}: {src} {flag}, empty-vector reuse={reuse}', file=sys.stderr)
                        print(result.stdout, file=sys.stderr, end='')
                        print(result.stderr, file=sys.stderr, end='')
                        result.check_returncode()
                assert a.read_bytes()==b.read_bytes(),(compiler,src,flag)
        print(f'{compiler}: 8 parser empty-vector ablations, byte-identical IR PASS',flush=True)
print('Compiler tuning qualification: PASS')
