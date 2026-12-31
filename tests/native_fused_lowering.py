#!/usr/bin/env python3
"""Mixed managed/scalar workload with required real fused lowering and IR parity."""
import argparse,hashlib,json,re,subprocess,tempfile
from pathlib import Path
from native_strict_cfg_regression import BASE,STRICT,ROOT

def fixture():
    lines=[]
    for i in range(32):
        lines.extend([f'fn managed{i}(x:int)->string:',f'    return "item-{i}-"+intToString(x+{i})',f'fn scalar{i}(x:int)->int:',f'    if x=={i}:',f'        return {i}+1',f'    return x+{i}'])
    lines+=['fn main():','    var sum=0']
    for i in range(32):
        lines.extend([f'    if managed{i}({i})!="item-{i}-{2*i}":',f'        throw Error("Failure", "managed-{i}")',f'    sum+=scalar{i}({i})'])
    lines+=['    println(sum)']
    return '\n'.join(lines)+'\n'

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('compiler',nargs='?',type=Path);p.add_argument('--write-fixture',type=Path);p.add_argument('--report-json',type=Path);a=p.parse_args()
    if a.write_fixture:a.write_fixture.write_text(fixture());return 0
    if not a.compiler or not a.report_json:p.error('compiler and report-json required')
    c=str(a.compiler.resolve(strict=True));rows=[]
    with tempfile.TemporaryDirectory(prefix='tj-fused-test-') as td:
        d=Path(td);src=d/'mixed.tj';src.write_text(fixture());ll=d/'out.ll';exe=d/'app'
        for profile in ('O0','O1','O2','O3','Os'):
            for gc,fibers in (('full','0'),('generational','1')):
                env=dict(STRICT,TJ_GC_MODE=gc,TJ_REQUIRE_GC='1',TJ_ENABLE_FIBERS=fibers,TJ_COMPILER_MEMORY_BUDGET_MB='2048',TJ_COMPILER_DYNAMIC_WORKERS='0',TJ_COMPILER_WORKER_TRACE='1',TJ_PARALLEL_TRACE='1')
                ref=None
                row={'profile':profile,'gc':gc,'fibers':fibers,'emissions':[],'pass':False};rows.append(row)
                for mode,w,f in [('serial','1','0'),('unfused','4','0'),('fused','4','1')]:
                    ll.unlink(missing_ok=True)
                    r=subprocess.run([c,'emit-ir',str(src),'-'+profile,'-o',str(ll)],cwd=ROOT,env=dict(env,TJ_COMPILER_WORKERS=w,TJ_COMPILER_FUSED_LOWER=f),capture_output=True,timeout=300)
                    log=r.stderr.decode(errors='replace');ok=r.returncode==0 and ll.is_file() and 'text_imports=0 legacy_escape=0' in log
                    digest=hashlib.sha256(ll.read_bytes()).hexdigest() if ok else None
                    if mode=='serial':ref=digest
                    fused=sum(map(int,re.findall(r'\bfused=(\d+)',log)));pool=max(map(int,re.findall(r'TJ pool workers=(\d+)',log)),default=0)
                    row['emissions'].append({'mode':mode,'exit':r.returncode,'sha256':digest,'fused_functions':fused,'pool_workers':pool,'pass':ok and digest==ref and (mode!='fused' or fused>0 and pool>=2),'diagnostic':log[-2000:] if not ok else ''})
                if all(x['pass'] for x in row['emissions']):
                    link=subprocess.run(['sh','dist/scripts/link-native.sh','runtime/tj_runtime.c',str(ll),str(exe),'-'+profile],cwd=ROOT,env=BASE,capture_output=True,timeout=300)
                    if link.returncode==0:
                        r=subprocess.run([str(exe)],cwd=ROOT,env=dict(BASE,TJ_GC_MODE=gc,TJ_ENABLE_FIBERS=fibers,TJ_GC_STRESS_EVERY='1',TJ_REQUIRE_GC='1'),capture_output=True,timeout=60)
                        row['pass']=r.returncode==0 and r.stdout==b'528\n';row['execution_exit']=r.returncode;row['stdout']=r.stdout.decode(errors='replace')
                    else:row['link_error']=link.stderr.decode(errors='replace')[-2000:]
                print(profile,gc,fibers,'PASS' if row['pass'] else 'FAIL',flush=True)
                a.report_json.write_text(json.dumps({'rows':rows,'pass':len(rows)==10 and all(x['pass'] for x in rows)},indent=2)+'\n')
    return 0 if len(rows)==10 and all(r['pass'] for r in rows) else 1
if __name__=='__main__':raise SystemExit(main())
