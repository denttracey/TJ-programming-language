#!/usr/bin/env python3
"""Compare the fast and reference frontend on the same compiler and input.

This is an ablation, not a comparison to an Architecture III binary. The
workload stresses repeated generic inference across a growing lexical scope.
"""
import argparse, hashlib, json, pathlib, platform, re, statistics, tempfile, time
from native_architecture_generic_scopes import BASE, require

p=argparse.ArgumentParser(description=__doc__)
p.add_argument('compiler');p.add_argument('--functions',type=int,default=150)
p.add_argument('--trials',type=int,default=3);p.add_argument('--report-json',type=pathlib.Path)
a=p.parse_args();assert a.functions>0 and a.trials>=3
c=pathlib.Path(a.compiler).resolve(strict=True)
text='fn identity[T](v:T)->T:\n    return v\n'+''.join(f'fn calc{i}(v:int)->int:\n    let x:int=v+{i}\n    return identity(x)\n' for i in range(a.functions))+f'fn main():\n    println(calc{a.functions-1}(1))\n'
base=dict(BASE,TJ_COMPILER_FRONTEND_TRACE='1',TJ_GC_MODE='generational')
settings={'fast':base,'reference':dict(base,TJ_COMPILER_FRONTEND_SCAN='0',TJ_COMPILER_SCOPE_CURSOR='0')}
rows={k:[] for k in settings}
with tempfile.TemporaryDirectory(prefix='tj-iv-frontend-') as tmp:
    d=pathlib.Path(tmp);src=d/'corpus.tj';src.write_text(text);out=d/'corpus.ll'
    for mode in settings: require([c,'check',src],settings[mode])
    for i in range(a.trials):
        for mode in (('fast','reference') if i%2==0 else ('reference','fast')):
            t=time.perf_counter();r=require([c,'check',src],settings[mode]);ms=(time.perf_counter()-t)*1000
            phases={k:int(v) for k,v in re.findall(r'TJ frontend (.*?) ms=(\d+)',r.stderr)}
            rows[mode].append({'check_ms':ms,'phases':phases});print(f'{mode}: check_ms={ms:.3f} phases={phases}',flush=True)
    hashes={}
    for mode in settings:
        require([c,'emit-ir',src,'-O3','-o',out],settings[mode]);hashes[mode]=hashlib.sha256(out.read_bytes()).hexdigest()
    assert len(set(hashes.values()))==1,hashes
    exe=d/'program';require([c,'build',src,'-O3','-o',exe],base)
    assert require([exe],base).stdout.strip()==str(a.functions)
med={k:statistics.median(x['check_ms'] for x in v) for k,v in rows.items()}
report={'schema':1,'platform':platform.platform(),'compiler_sha256':hashlib.sha256(c.read_bytes()).hexdigest(),'source_sha256':hashlib.sha256(text.encode()).hexdigest(),'functions':a.functions,'trials':rows,'median_check_ms':med,'reference_to_fast_ratio':med['reference']/med['fast'],'ir_sha256':hashes['fast'],'verified_checksum':a.functions}
print(f'Frontend ablation: PASS; median fast={med["fast"]:.3f} ms reference={med["reference"]:.3f} ms ratio={report["reference_to_fast_ratio"]:.3f}x')
if a.report_json:a.report_json.write_text(json.dumps(report,indent=2)+'\n')
