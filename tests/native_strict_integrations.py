#!/usr/bin/env python3
"""Strict O3 desktop and live HTTP qualification. No compatibility retry."""
import argparse, json, os, platform, sys, tempfile
from pathlib import Path
from native_strict_cfg_regression import BASE, STRICT, run, detail
from native_web import web_cases, ENV
from native_web_extended import concurrent_cases, framing_cases, tls_cases

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('compilers',nargs='+');p.add_argument('--report-json',type=Path);a=p.parse_args();reports=[]
    with tempfile.TemporaryDirectory(prefix='tj-strict-integrations-') as td:
        d=Path(td)
        for i,c in enumerate(a.compilers):
            c=str(Path(c).resolve(strict=True)); report={'compiler':c,'cases':[]};reports.append(report)
            def build(src,exe):
                ll=d/'program.ll';ll.unlink(missing_ok=True);exe.unlink(missing_ok=True)
                result=run([c,'emit-ir',src,'-O3','-o',ll],STRICT)
                assert result.returncode==0 and ll.is_file() and 'text_imports=0 legacy_escape=0' in detail(result),detail(result)
                result=run(['sh','dist/scripts/link-native.sh','runtime/tj_runtime.c',ll,exe,'-O3'],BASE)
                assert result.returncode==0 and exe.is_file(),detail(result)
            def check(name,fn):
                row={'case':name,'pass':False};report['cases'].append(row)
                try: fn();row['pass']=True
                except Exception as e: row['diagnostic']=repr(e)
                print(f"{c}: {name}: {'PASS' if row['pass'] else 'FAIL'}",flush=True)
            # Existing GUI driver verifies real events under Xvfb, lifecycle,
            # image handling and link isolation. Wrapper rejects all non-O3
            # builds and requires a retained-module trace before linking.
            wrapper=d/f'tjc-strict-{i}'
            wrapper.write_text('#!'+sys.executable+'\n'+'''import os,sys,subprocess,tempfile,pathlib
from pathlib import Path
if len(sys.argv)!=6 or sys.argv[1]!='build' or sys.argv[3]!='-O3' or sys.argv[4]!='-o': raise SystemExit('strict integration wrapper: expected build SOURCE -O3 -o OUTPUT')
with tempfile.TemporaryDirectory() as t:
    ll=str(Path(t)/'source.ll')
    p=subprocess.run([COMPILER,'emit-ir',sys.argv[2],'-O3','-o',ll],env=STRICT,capture_output=True)
    if p.returncode or not Path(ll).is_file() or b'text_imports=0 legacy_escape=0' not in p.stdout+p.stderr:
        sys.stderr.buffer.write(p.stdout+p.stderr);raise SystemExit(1)
    raise SystemExit(subprocess.call(['sh','dist/scripts/link-native.sh','runtime/tj_runtime.c',ll,sys.argv[5],'-O3'],env=BASE))
'''.replace('COMPILER',repr(c)).replace('env=STRICT','env=dict(os.environ, **'+repr({k:v for k,v in STRICT.items() if k.startswith('TJ_')})+')').replace('env=BASE','env={k:v for k,v in os.environ.items() if k in ("TJ_CACHE_DIR", "TJ_BUILD_SCRIPTS_ROOT") or not k.startswith("TJ_")}'))
            wrapper.chmod(0o755)
            def gui():
                r=run([sys.executable,'tests/native_gui.py',wrapper],BASE,timeout=900)
                print(detail(r),flush=True);assert r.returncode==0,detail(r)
            check('desktop (AppKit interactive event tests remain manual on macOS)' if platform.system()=='Darwin' else 'desktop X11',gui)
            demo=d/'demo';client=d/'client'
            def web():
                build('examples/tj-web-demo.tj',demo);build('examples/phase_i_tls_client.tj',client)
                for fibers in ('0','1'):
                    env=dict(ENV,TJ_ENABLE_FIBERS=fibers)
                    assert web_cases(demo,env)==18
                    concurrent_cases(demo,env);framing_cases(demo,env);tls_cases(demo,client,d,env)
            check('live HTTP, framing, TLS and concurrency (both schedulers)',web)
    if a.report_json:a.report_json.write_text(json.dumps({'schema':1,'reports':reports},indent=2)+'\n')
    return 0 if all(r['pass'] for c in reports for r in c['cases']) else 1
if __name__=='__main__':raise SystemExit(main())
