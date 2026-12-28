#!/usr/bin/env python3
"""ASan/UBSan on emitted TJ IR, runtime and native GUI bridge.
Platform frameworks and X11 system libraries are not instrumented."""
import os, sys, subprocess, tempfile, re, platform
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
os.chdir(ROOT)
env=dict(os.environ,TJ_PATH=str(ROOT),TJ_COMPILER_WORKERS='auto',TJ_GC_MODE='generational',TJ_GC_NURSERY_BYTES='33554432',ASAN_OPTIONS='detect_leaks=0:halt_on_error=1',UBSAN_OPTIONS='halt_on_error=1:print_stacktrace=1')
cc=os.environ.get('CC','clang')
flags=['-O1','-g','-fno-omit-frame-pointer','-fsanitize=address,undefined','-fno-sanitize-recover=all']

def run(cmd,extra=None,timeout=180):
    r=subprocess.run(cmd,env=dict(env,**(extra or {})),capture_output=True,text=True,timeout=timeout)
    if r.returncode: raise AssertionError((cmd,r.returncode,r.stdout,r.stderr))
    return r.stdout

with tempfile.TemporaryDirectory(prefix='tj-gui-asan-') as path:
    p=Path(path); runtime=p/'runtime.o'; backend=p/'gui.o'; exe=p/'smoke'
    run([cc,*flags,'-pthread','-DTJ_NATIVE_GUI','-c','runtime/tj_runtime.c','-o',str(runtime)])
    mac=platform.system()=='Darwin'
    run([cc,*flags,*(['-fobjc-arc'] if mac else []),'-c','runtime/gui/appkit.m' if mac else 'runtime/gui/x11.c','-o',str(backend)])
    link=['-framework','AppKit'] if mac else ['-lX11','-ldl','-lm']
    for compiler in sys.argv[1:] or ['./tjc','./tjc-stage2-rebuilt']:
        for fixture,expected in [('native_gui_smoke','Native GUI smoke: PASS'),('native_gui_extended_test','Native GUI extended: PASS'),('native_child_test','Native child: PASS'),('native_gui_image_test','Native GUI images: PASS'),('native_gui_geometry_test','Native GUI geometry: PASS')]:
            if fixture=='native_gui_image_test' and os.getenv('TJ_GUI_SKIP_IMAGES')=='1':
                print('SKIP optional GUI image provider');continue
            raw=p/'raw.ll'; annotated=p/'san.ll'; obj=p/'app.o'
            run([compiler,'emit-ir',f'examples/{fixture}.tj','-o',str(raw)])
            text,n=re.subn(r'(?m)^(define [^\n]*?)\s*\{$',r'\1 sanitize_address {',raw.read_text()); assert n
            annotated.write_text(text)
            run([cc,*flags,'-Wno-override-module','-c',str(annotated),'-o',str(obj)])
            run([cc,*flags,str(obj),str(runtime),str(backend),'-pthread',*link,'-o',str(exe)])
            for mode in ('0','1'):
                cmd=[str(exe)] if mac else ['xvfb-run','-a','-s','-screen 0 800x600x24 -noreset',str(exe)]
                out=run(cmd,{'TJ_ENABLE_FIBERS':mode,'TJ_POOL_INITIAL_WORKERS':'4','TJ_GC_STRESS_EVERY':'1'},60)
                assert expected in out,out
                print(f'{compiler}: {fixture} ASan/UBSan fibers={mode} PASS',flush=True)
print('Native GUI sanitizer checks: PASS')
