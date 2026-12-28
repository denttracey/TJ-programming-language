#!/usr/bin/env python3
"""Strict MVT file, layout, loop, conditional, and escaping regression."""
import os,subprocess,sys,tempfile
from pathlib import Path
root=Path(__file__).resolve().parents[1]
base={k:v for k,v in os.environ.items() if k in ("TJ_CACHE_DIR", "TJ_BUILD_SCRIPTS_ROOT") or not k.startswith('TJ_')}
base.update(TJ_PATH=str(root),TJ_COMPILER_BACKEND='strict',TJ_COMPILER_WORKERS='1')
with tempfile.TemporaryDirectory(prefix='tj-mvt-') as tmp:
    exe=Path(tmp)/'mvt'
    for compiler in sys.argv[1:]:
        c=Path(compiler).resolve(strict=True)
        for profile in ('-O0','-O1','-O2','-O3','-Os'):
            subprocess.run([str(c),'build','examples/web_mvt_test.tj',profile,'-o',str(exe)],cwd=root,env=base,check=True,timeout=180)
            for gc in ('full','generational'):
                for fibers in ('0','1'):
                    result=subprocess.run([str(exe)],cwd=root,env=dict(base,TJ_GC_MODE=gc,TJ_GC_STRESS_EVERY='1',TJ_REQUIRE_GC='1',TJ_ENABLE_FIBERS=fibers),capture_output=True,text=True,check=True,timeout=60)
                    assert result.stdout=='MVT PASS\n',result.stdout+result.stderr
            print(f'{c} {profile}: MVT 4/4 PASS',flush=True)
