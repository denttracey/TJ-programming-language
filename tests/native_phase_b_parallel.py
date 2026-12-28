#!/usr/bin/env python3
"""Require identical retained IR under serial and genuinely parallel native lowering."""
import argparse, hashlib, json, re, tempfile
from pathlib import Path
from native_strict_cfg_regression import BASE, STRICT, run, detail

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('compilers',nargs=2);p.add_argument('--report-json',type=Path,required=True);a=p.parse_args()
    compilers=[str(Path(c).resolve(strict=True)) for c in a.compilers]
    report={'schema':1,'rows':[],'pass':False}
    def save():a.report_json.write_text(json.dumps(report,indent=2)+'\n')
    with tempfile.TemporaryDirectory(prefix='tj-b-parallel-') as td:
        d=Path(td);src=d/'parallel.tj';ll=d/'out.ll';exe=d/'app'
        lines=[]
        for i in range(40):
            lines.extend([f'fn leaf{i}(x: int) -> int:',f'    return x * 3 + {i}',f'fn branch{i}(x: int) -> int:',f'    if x < 5:',f'        return leaf{i}(x)',f'    return leaf{i}(x + 1)'])
        lines+=['fn main():','    var sum = 0',*[f'    sum += branch{i}({i%9})' for i in range(40)],'    println(sum)'];src.write_text('\n'.join(lines)+'\n')
        expected=str(sum(3*(i%9+(i%9>=5))+i for i in range(40))).encode()+b'\n'
        for ci,c in enumerate(compilers):
            for source,profile in [(src,p) for p in ('O0','O1','O2','O3','Os')]+[(Path('selfhost/compiler_driver.tj'),'O3')]:
                row={'compiler':c,'source':source.name,'profile':profile,'emissions':[],'runs':[],'pass':False};report['rows'].append(row)
                configs=[('1','full','0'),('2','full','0'),('4','generational','1'),('auto','generational','0')]
                for workers,gc,fiber in configs:
                    ll.unlink(missing_ok=True)
                    env=dict(STRICT,TJ_COMPILER_WORKERS=workers,TJ_COMPILER_DYNAMIC_WORKERS='0',TJ_COMPILER_WORKER_TRACE='1',TJ_PARALLEL_TRACE='1',TJ_GC_MODE=gc,TJ_ENABLE_FIBERS=fiber,TJ_REQUIRE_GC='1')
                    try:
                        r=run([c,'emit-ir',source,'-'+profile,'-o',ll],env,timeout=600)
                        trace=(r.stdout+r.stderr).decode(errors='replace')
                        counts=[int(x) for x in re.findall(r'TJ compiler [^\n]*?workers=(\d+)',trace)]
                        ok=r.returncode==0 and ll.is_file() and 'text_imports=0 legacy_escape=0' in trace
                        pool=[int(x) for x in re.findall(r'TJ pool workers=(\d+)',trace)]
                        cap_ok=not pool or max(pool)<=max(counts,default=1)
                        ok=ok and cap_ok
                        row['emissions'].append({'requested':workers,'gc':gc,'fiber':fiber,'returncode':r.returncode,'pool_workers':pool,'pool_cap_ok':cap_ok,'actual_worker_counts':counts,'hash':hashlib.sha256(ll.read_bytes()).hexdigest() if ok else None,'pass':ok,'diagnostic':detail(r) if not ok else ''})
                    except Exception as e:row['emissions'].append({'requested':workers,'pass':False,'diagnostic':str(e)})
                hashes={x.get('hash') for x in row['emissions']};same=len(hashes)==1 and None not in hashes
                parallel=any(max(x.get('actual_worker_counts',[]),default=0)>1 for x in row['emissions'])
                row['identical']=same;row['observed_parallel_workers']=parallel
                if same and source==src:
                    r=run(['sh','dist/scripts/link-native.sh','runtime/tj_runtime.c',ll,exe,'-'+profile],BASE)
                    if r.returncode:row['diagnostic']=detail(r)
                    else:
                        for gc in ('full','generational'):
                            for fiber in ('0','1'):
                                r=run([exe],dict(BASE,TJ_GC_MODE=gc,TJ_ENABLE_FIBERS=fiber,TJ_GC_STRESS_EVERY='5',TJ_REQUIRE_GC='1'))
                                row['runs'].append({'gc':gc,'fiber':fiber,'pass':r.returncode==0 and r.stdout==expected,'diagnostic':detail(r)})
                # Go retained lowering is serial; request parity, not a false parallel claim.
                row['pass']=same and (ci==0 or parallel) and (source!=src or len(row['runs'])==4 and all(x['pass'] for x in row['runs']))
                save();print(c,source.name,profile,'PASS' if row['pass'] else 'FAIL',flush=True)
    report['pass']=len(report['rows'])==12 and all(x['pass'] for x in report['rows']);save();return 0 if report['pass'] else 1
if __name__=='__main__':raise SystemExit(main())
