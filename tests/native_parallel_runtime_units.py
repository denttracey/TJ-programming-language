#!/usr/bin/env python3
"""Run parallel runtime white-box units, optionally with ThreadSanitizer."""
import argparse,json,os,shutil,subprocess,sys,tempfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
BASE={k:v for k,v in os.environ.items() if k in ("TJ_CACHE_DIR", "TJ_BUILD_SCRIPTS_ROOT") or not k.startswith('TJ_')}
BASE.update(TJ_COMPILER_WORKERS='4',TJ_COMPILER_MEMORY_BUDGET_MB='1024',TJ_COMPILER_ARENAS='1',TJ_COMPILER_ARENA_KIB='8',TJ_COMPILER_EPOCH_COLLECT='1',TJ_COMPILER_PARALLEL_SWEEP='auto',TJ_COMPILER_IR_ARENAS='1',TJ_COMPILER_ARENA_LIMIT_MB='1',TJ_GC_WORKERS='4',TJ_GC_PARALLEL_MIN_OBJECTS='1',TJ_COMPILER_DYNAMIC_WORKERS='0',TJ_GC_NURSERY_BYTES='33554432',TJ_REQUIRE_GC='1',TSAN_OPTIONS='halt_on_error=1')
UNITS=['native_gc_parallel_unit','native_compiler_epoch_unit','native_compiler_indexed_epoch_unit','native_compiler_ir_region_unit','native_compiler_worker_cap_unit','native_compiler_value_cache_unit','native_map_hash_unit','native_phase5_buffer_unit']
def main():
    p=argparse.ArgumentParser(description=__doc__);mode=p.add_mutually_exclusive_group();mode.add_argument('--tsan',action='store_true');mode.add_argument('--asan',action='store_true');p.add_argument('--report-json',type=Path,required=True);p.add_argument('--units',nargs='+',choices=UNITS,default=UNITS);a=p.parse_args();rows=[]
    cc=shutil.which(os.getenv('CC','clang')); assert cc
    with tempfile.TemporaryDirectory(prefix='tj-parallel-units-') as td:
        for name in a.units:
            exe=Path(td)/name
            flags=['-O2','-pthread']; libs=['-ldl','-lm'] if sys.platform.startswith('linux') else []
            if a.asan:
                flags=['-O1','-g','-fno-omit-frame-pointer','-pthread','-fsanitize=address,undefined','-fno-sanitize-recover=all']
            if a.tsan:
                flags=['-O1','-g','-fno-omit-frame-pointer','-pthread','-fsanitize=thread']
                swift=Path(cc).resolve().parent.parent/'lib/swift/linux'
                if sys.platform.startswith('linux') and (swift/'libdispatch.so').is_file():libs+=['-L'+str(swift),'-Wl,-rpath,'+str(swift),'-ldispatch','-lBlocksRuntime']
            r=subprocess.run([cc,*flags,str(ROOT/'tests'/f'{name}.c'),*libs,'-o',str(exe)],cwd=ROOT,env=BASE,capture_output=True,text=True,timeout=180)
            if r.returncode:rows.append({'unit':name,'pass':False,'compile':r.stderr});continue
            for gc in ('full','generational'):
                for args in ([[],['transition','require-workers']] if name=='native_gc_parallel_unit' else ([[],['ordinary']] if name=='native_compiler_value_cache_unit' else [[]])):
                    cmd=[str(exe),*args]
                    if a.tsan:cmd=[sys.executable,str(ROOT/'tests/run_bounded.py'),'--timeout','180','--retry-tsan','--',*cmd]
                    env=dict(BASE,ASAN_OPTIONS='detect_leaks=0:halt_on_error=1',TJ_GC_MODE=gc,TJ_COMPILER_IR_ARENAS='1' if name=='native_compiler_ir_region_unit' else '0',TJ_COMPILER_ARENA_LIMIT_MB='1' if name=='native_compiler_ir_region_unit' else '64')
                    r=subprocess.run(cmd,cwd=ROOT,env=env,capture_output=True,text=True,timeout=240)
                    ok=r.returncode==0 and 'PASS' in r.stdout and 'WARNING: ThreadSanitizer' not in r.stderr
                    rows.append({'unit':name,'gc':gc,'args':args,'exit':r.returncode,'pass':ok,'stdout':r.stdout,'stderr':r.stderr});print(name,gc,args,'PASS' if ok else 'FAIL',flush=True)
                    a.report_json.write_text(json.dumps({'tsan':a.tsan,'asan':a.asan,'rows':rows},indent=2)+'\n')
    expected=sum(4 if n in ('native_gc_parallel_unit','native_compiler_value_cache_unit') else 2 for n in a.units)
    ok=len(rows)==expected and all(r['pass'] for r in rows);a.report_json.write_text(json.dumps({'tsan':a.tsan,'asan':a.asan,'rows':rows,'pass':ok},indent=2)+'\n');return 0 if ok else 1
if __name__=='__main__':raise SystemExit(main())
