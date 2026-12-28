#!/usr/bin/env python3
"""Both compiler frontends and GC modes for the raw numeric formatter ABI."""
import argparse, json, os, pathlib, subprocess, tempfile
P=pathlib.Path
ROOT=P(__file__).resolve().parents[1]
def main():
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('compilers',nargs='+',type=P);ap.add_argument('--report-json',type=P,required=True);a=ap.parse_args(); report=a.report_json.resolve();report.parent.mkdir(parents=True,exist_ok=True)
    rows=[];env={k:v for k,v in os.environ.items() if k == 'TJ_BUILD_SCRIPTS_ROOT' or not k.startswith('TJ_')};env.update(TJ_COMPILER_INTERNALS='1',TJ_COMPILER_WORKERS='1',TJ_PATH=str(ROOT))
    def run(cmd,settings):
        p=subprocess.run([str(x) for x in cmd],cwd=ROOT,env=settings,text=True,capture_output=True,timeout=180)
        if p.returncode:raise RuntimeError(f'{cmd}: {p.returncode}\n{p.stdout}\n{p.stderr}')
        return p.stdout+p.stderr
    with tempfile.TemporaryDirectory(prefix='tj-raw-format-') as td:
        ll=P(td)/'test.ll';exe=P(td)/'test';src=ROOT/'tests/compiler_raw_format_span_test.tj'
        for compiler in a.compilers:
            compiler=compiler.resolve(strict=True)
            for mode in ('0','1'):
                for opt in ('-O0','-O3'):
                    settings=dict(env,TJ_COMPILER_RAW_FORMAT_SPAN=mode)
                    run([compiler,'emit-ir',src,opt,'-o',ll],settings)
                    raw='call ptr @tj_compiler_format_span_raw(' in ll.read_text()
                    assert raw==(mode=='1'),(compiler,mode,opt,raw)
                    run(['sh','dist/scripts/link-native.sh','runtime/tj_runtime.c',ll,exe,opt],settings)
                    for gc in ('full','generational'):
                        out=run([exe],dict(settings,TJ_GC_MODE=gc,TJ_GC_STRESS_EVERY='1'))
                        assert 'Raw compiler formatter: PASS' in out,out
                        rows.append(dict(compiler=str(compiler),raw=raw,opt=opt,gc=gc,pass_=True));report.write_text(json.dumps({'runs':rows},indent=2)+'\n')
                    print(compiler.name,mode,opt,'2/2 PASS',flush=True)
    return 0
if __name__=='__main__':raise SystemExit(main())
