#!/usr/bin/env python3
"""Qualify self-host auto admission, bounded leaf pools and deterministic output."""
import argparse, hashlib, json, re, subprocess, tempfile, sys
import os
from pathlib import Path
from native_strict_cfg_regression import STRICT


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('compiler', type=Path)
    p.add_argument('--report-json', required=True, type=Path)
    p.add_argument('--timeout', type=int, default=600)
    p.add_argument('--constrain-pthread-stack', action='store_true',
                   help='Linux: inject a 512 KiB default pthread stack; macOS: use its native defaults')
    a = p.parse_args()
    c = str(a.compiler.resolve(strict=True))
    configurations = [('1','0','full','0'), ('auto','0','generational','0'),
                      ('auto','1','generational','0'), ('auto','1','full','1'),
                      ('4','0','generational','1')]
    rows = []
    stack_policy = 'platform_default'
    def save():
        a.report_json.write_text(json.dumps({'pthread_stack_policy':stack_policy,'rows':rows,'pass':len(rows)==len(configurations) and all(r['pass'] for r in rows) and any(r['requested']=='auto' and max(r.get('pool_workers',[]),default=0)>=2 for r in rows)},indent=2)+'\n')
    with tempfile.TemporaryDirectory(prefix='tj-auto-workers-') as td:
        output = Path(td)/'out.ll'
        injected = {}
        if a.constrain_pthread_stack:
            if sys.platform.startswith('linux'):
                so = Path(td)/'small-stack.so'
                source = Path(__file__).resolve().with_name('native_compiler_small_stack.c')
                subprocess.run([os.getenv('CC','clang'),'-shared','-fPIC','-pthread',str(source),'-o',str(so)],check=True)
                injected['LD_PRELOAD'] = str(so)
                stack_policy = 'linux_default_512_kib'
            elif sys.platform == 'darwin':
                stack_policy = 'darwin_native_default'
            else:
                p.error('stack regression is supported on Linux and macOS')
            # Explicit four-lane pthread lowering and both GC policies.
            configurations.extend([('4','0','generational','0'),('4','0','full','0')])
        reference = None
        for w,d,gc,f in configurations:
            output.unlink(missing_ok=True)
            row = {'requested':w,'dynamic':d,'gc':gc,'fibers':f,'pass':False}
            rows.append(row)
            env = dict(STRICT,TJ_COMPILER_WORKERS=w,TJ_COMPILER_DYNAMIC_WORKERS=d,
                       TJ_GC_MODE=gc,TJ_REQUIRE_GC='1',TJ_ENABLE_FIBERS=f,
                       TJ_COMPILER_WORKER_TRACE='1',TJ_PARALLEL_TRACE='1')
            env.update(injected)
            try:
                r = subprocess.run([c,'emit-ir','selfhost/compiler_driver.tj','-O3','-o',str(output)],env=env,capture_output=True,timeout=a.timeout)
                trace=(r.stdout+r.stderr).decode(errors='replace')
                row['exit']=r.returncode
                row['trace']=trace
                row['admitted']=[int(n) for n in re.findall(r'TJ compiler [^\n]*?workers=(\d+)',trace)]
                row['pool_workers']=[int(n) for n in re.findall(r'TJ pool workers=(\d+)',trace)]
                row['lowering_lanes']=[int(n) for n in re.findall(r'TJ compiler lowering wave lanes=(\d+)',trace)]
                if r.returncode==0 and output.is_file() and 'text_imports=0 legacy_escape=0' in trace:
                    row['sha256']=hashlib.sha256(output.read_bytes()).hexdigest()
                    if w=='1': reference=row['sha256']
                    row['pass']=row['sha256']==reference and max(row['pool_workers'],default=1)<=max(row['admitted'],default=1)
            except subprocess.TimeoutExpired as e:
                row['exit']=124
                row['trace']=(e.stderr or b'').decode(errors='replace')
            save()
            print(w,d,gc,f,'PASS' if row['pass'] else 'FAIL',flush=True)
    return 0 if json.loads(a.report_json.read_text())['pass'] else 1
if __name__=='__main__': raise SystemExit(main())
