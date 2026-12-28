#!/usr/bin/env python3
"""Stage 2 legacy/explicit build parity, diagnostics and safe option handling."""
import argparse, os, subprocess, tempfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('compiler',type=Path)
a=parser.parse_args(); compiler=a.compiler.resolve(strict=True)
env={k:v for k,v in os.environ.items() if k in ("TJ_CACHE_DIR", "TJ_BUILD_SCRIPTS_ROOT") or not k.startswith('TJ_')}
env.update(TJ_PATH=str(ROOT), TJ_RUNTIME=str(ROOT/'runtime/tj_runtime.c'))
source=str(ROOT/'examples/hello.tj')
with tempfile.TemporaryDirectory(prefix='tj-cli-') as temp:
    tmp=Path(temp)
    def run(*args, trace=False):
        p=subprocess.run([str(compiler),*args],cwd=tmp,env=dict(env, **({'TJ_COMPILER_FINAL_TRACE':'1'} if trace else {})),capture_output=True,text=True,timeout=180)
        return p
    for flags in [('build',source,'-o','explicit','-O0'),(source,'-o','shorthand','-O0'),(source,'positional','-O0')]:
        p=run(*flags); print(flags,p.returncode,p.stdout,p.stderr)
        assert p.returncode==0 and 'TJ retained' not in p.stderr and 'TJ finalization' not in p.stderr
    for name in ('explicit','shorthand','positional'):
        assert (tmp/name).is_file()
        p=subprocess.run([str(tmp/name)],capture_output=True,timeout=30)
        assert p.returncode==0
    for flags in [(source,'-o'),(source,'-o','-bad'),(source,'--bad'),('check',source,'--bad'),('tokens',source,'--bad'),('run',source,'--bad')]:
        p=run(*flags); print(flags,p.returncode,p.stderr)
        assert p.returncode==2 and 'Usage:' in p.stderr
    assert not (tmp/'-o.ll').exists() and not (tmp/'-bad.ll').exists()
    p=run('emit-ir',source,'-o','trace.ll',trace=True)
    assert p.returncode==0 and 'text_imports=0 legacy_escape=0' in p.stderr
print('Native CLI usage and opt-in diagnostics: PASS')
