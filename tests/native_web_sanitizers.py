#!/usr/bin/env python3
"""ASan/UBSan instrumentation of live TJ HTTP, TLS and streaming fixtures."""
import argparse, os, re, subprocess, sys, tempfile
from pathlib import Path
from native_web_extended import ENV, concurrent_cases, framing_cases, tls_cases
ROOT=Path(__file__).resolve().parents[1]

def cmd(args, env=ENV):
    p=subprocess.run([str(x) for x in args],cwd=ROOT,env=env,capture_output=True,timeout=300)
    assert p.returncode==0,(args,p.returncode,p.stdout[-2000:],p.stderr[-4000:])

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('compilers',nargs='*',default=['./tjc','./tjc-stage2-rebuilt']);p.add_argument('--skip-tls',action='store_true');a=p.parse_args()
    env=dict(ENV,ASAN_OPTIONS='detect_stack_use_after_return=1:detect_leaks=0:halt_on_error=1',UBSAN_OPTIONS='halt_on_error=1:print_stacktrace=1')
    cc=os.environ.get('CC','clang');flags=['-fsanitize=address,undefined','-fno-sanitize-recover=all'];extra=['-ldl','-lm'] if sys.platform.startswith('linux') else []
    with tempfile.TemporaryDirectory(prefix='tj-live-web-san-') as td:
        temp=Path(td);runtime=temp/'runtime.o';cmd([cc,'-O1','-g','-fno-omit-frame-pointer',*flags,'-pthread','-c','runtime/tj_runtime.c','-o',runtime])
        for compiler in a.compilers:
            binaries=[]
            for fixture in ('tj-web-demo','phase_i_tls_client'):
                raw=temp/'raw.ll';instrumented=temp/'instrumented.ll';obj=temp/'program.o';exe=temp/fixture
                cmd([compiler,'emit-ir','examples/'+fixture+'.tj','-o',raw]);ir,n=re.subn(r'(?m)^(define [^\n]*?)\s*\{$',r'\1 sanitize_address {',raw.read_text());assert n
                instrumented.write_text(ir);cmd([cc,'-O1','-g','-fno-omit-frame-pointer','-Wno-override-module',*flags,'-c',instrumented,'-o',obj]);cmd([cc,*flags,obj,runtime,'-pthread',*extra,'-o',exe]);binaries.append(exe)
            for fibers in ('0','1'):
                configured=dict(env,TJ_ENABLE_FIBERS=fibers)
                concurrent_cases(binaries[0],configured);framing_cases(binaries[0],configured)
                if not a.skip_tls:tls_cases(*binaries,temp,configured)
                print(f'{compiler}: ASan/UBSan live web/TLS, fibers={fibers} PASS',flush=True)
