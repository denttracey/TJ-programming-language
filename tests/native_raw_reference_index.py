#!/usr/bin/env python3
"""Check both boxed and raw reference indexing, GC roots, bounds, identity and IR."""
import argparse,json,os,pathlib,subprocess,tempfile
ROOT=pathlib.Path(__file__).resolve().parents[1]
def main():
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('compilers',nargs='+',type=pathlib.Path);ap.add_argument('--report-json',type=pathlib.Path,required=True);a=ap.parse_args()
    report=a.report_json.resolve();report.parent.mkdir(parents=True,exist_ok=True); rows=[]
    base={k:v for k,v in os.environ.items() if k == 'TJ_BUILD_SCRIPTS_ROOT' or not k.startswith('TJ_')};base.update(TJ_PATH=str(ROOT),TJ_COMPILER_INTERNALS='1',TJ_COMPILER_BACKEND='strict',TJ_COMPILER_WORKERS='1')
    def run(cmd,env):
        p=subprocess.run([str(x) for x in cmd],cwd=ROOT,env=env,capture_output=True,text=True,timeout=180)
        if p.returncode:raise RuntimeError(f'{cmd}: {p.returncode}\n{p.stdout}\n{p.stderr}')
        return p.stdout+p.stderr
    with tempfile.TemporaryDirectory(prefix='tj-ref-index-') as td:
        ll=pathlib.Path(td)/'test.ll';exe=pathlib.Path(td)/'test';src=ROOT/'examples/native_raw_reference_index_test.tj'
        for c in a.compilers:
            c=c.resolve(strict=True)
            for mode in ('0','1'):
                for opt in ('-O0','-O3'):
                    env=dict(base,TJ_COMPILER_RAW_REF_INDEX=mode)
                    run([c,'emit-ir',src,opt,'-o',ll],env);ir=ll.read_text();r='call ptr @tj_array_index_ref_raw(' in ir;w='call void @tj_array_set_ref_raw(' in ir
                    assert r==(mode=='1') and w==(mode=='1'),(c,mode,opt,r,w)
                    run(['sh','dist/scripts/link-native.sh','runtime/tj_runtime.c',ll,exe,opt],env)
                    for gc in ('full','generational'):
                        out=run([exe],dict(env,TJ_GC_MODE=gc,TJ_GC_STRESS_EVERY='1'))
                        assert 'Raw reference array indexing: PASS' in out,(c,out)
                        rows.append(dict(compiler=str(c),mode=mode,opt=opt,gc=gc,raw_read=r,raw_write=w,passed=True));report.write_text(json.dumps({'runs':rows},indent=2)+'\n')
                    print(c.name,mode,opt,'2/2 PASS',flush=True)
if __name__=='__main__':main()
