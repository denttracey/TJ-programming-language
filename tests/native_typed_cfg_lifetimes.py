#!/usr/bin/env python3
"""Typed CFG promotion, late escape materialization, cross-block root lifetimes."""
import argparse,itertools,json,os,pathlib,tempfile
from native_direct_fields import run,profile,ROOT
from native_scalar_constructors import body
FIXTURE='struct Record:\n    x: int\n    text: string\nfn branch(flag: bool, x: int, s: string) -> int:\n    let p=Record{x:x,text:s}\n    if flag:\n        p.x=x+1\n    else:\n        p.x=x+2\n    return p.x\nfn escape(p: Record) -> Record:\n    return p\nfn branchEscape(flag: bool, x: int, s: string) -> int:\n    let p=Record{x:x,text:s}\n    if flag:\n        p.x=x+1\n        let r=escape(p)\n        return r.x\n    return p.x\nfn branchReference(flag: bool, x: int, s: string) -> string:\n    let p=Record{x:x,text:s}\n    if flag:\n        p.x=x+1\n        let r=escape(p)\n        return r.text\n    return p.text\nfn loop(n:int) -> int:\n    var i=0\n    var total=0\n    while i<n:\n        let p=escape(Record{x:i,text:"ok"})\n        if i%2==0:\n            total+=p.x+len(p.text)\n        else:\n            total+=p.x+1\n        i+=1\n    return total\nfn main():\n    if branch(true,4,"abc")!=5 || branch(false,4,"abc")!=6 || branchEscape(true,4,"abc")!=5 || branchEscape(false,4,"abc")!=4 || loop(10)!=60 || branchReference(true,4,"abc")!="abc" || branchReference(false,4,"xyz")!="xyz":\n        throw Error("Failure", "bad branch")\n    println("Typed CFG: PASS")\n'

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('compilers',nargs='+');p.add_argument('--report-json',type=pathlib.Path);a=p.parse_args()
    env={k:v for k,v in os.environ.items() if k == 'TJ_BUILD_SCRIPTS_ROOT' or not k.startswith('TJ_') or k in ("TJ_CACHE_DIR", "TJ_BUILD_SCRIPTS_ROOT")};env.update(TJ_PATH=str(ROOT),TJ_COMPILER_INTERNALS='1',TJ_COMPILER_BACKEND='strict',TJ_COMPILER_WORKERS='1')
    reports=[]
    with tempfile.TemporaryDirectory(prefix='tj-typed-cfg-') as td:
        work=pathlib.Path(td);src=work/'fixture.tj';src.write_text(FIXTURE)
        for ci,c in enumerate(a.compilers):
            c=pathlib.Path(c).resolve();rows={}
            for mode,typed,life in [('boxed','0','0'),('typed','1','0'),('cross-block','1','1')]:
                ll=work/f'{ci}-{mode}.ll';exe=work/f'{ci}-{mode}'
                settings=dict(env,TJ_COMPILER_SCALAR_CONSTRUCTOR_IR=typed,TJ_COMPILER_SCALAR_FIELD_IR=typed,TJ_COMPILER_CROSS_BLOCK_LIFETIME=life)
                run([c,'emit-ir',src,'-O3','-o',ll],settings)
                ir=ll.read_text();private=body(ir,'branch');escape=body(ir,'branchEscape');ref=body(ir,'branchReference');loop=body(ir,'loop')
                if typed=='1':
                    assert 'call ptr @tj_struct_direct(' not in private and 'call ptr @tj_struct_fixed(' not in private,(c,private)
                    for f in (escape,ref):
                        assert f.count('call ptr @tj_struct_direct(')==1 and 'call ptr @tj_struct_direct(' not in f.split('sir.b1:')[0],(c,f)
                        assert 'call ptr @tj_int(' not in f,(c,f)
                clears=loop.count('store ptr null, ptr %sir.root.')
                run(['sh','dist/scripts/link-native.sh','runtime/tj_runtime.c',ll,exe,'-O3'],env)
                for gc,raw,stress in itertools.product(('full','generational'),('0','1'),('1','5')):
                    run([exe],dict(env,TJ_GC_MODE=gc,TJ_UNBOXED_FIELDS=raw,TJ_GC_STRESS_EVERY=stress),'Typed CFG: PASS')
                prof=profile(run([exe],dict(env,TJ_GC_MODE='full',TJ_ALLOC_SITE_PROFILE='1'),'Typed CFG: PASS').stderr)
                rows[mode]={'loop_root_clears':clears,'profile':prof,'executions':8}
                print(f'{c}: {mode}: 8/8 PASS; loop clears={clears}; managed requests={prof["requests"]}',flush=True)
            assert rows['cross-block']['loop_root_clears']>rows['typed']['loop_root_clears'],(c,rows)
            assert rows['typed']['profile']['requests']<rows['boxed']['profile']['requests'],(c,rows)
            reports.append({'compiler':str(c),'modes':rows})
    if a.report_json:a.report_json.write_text(json.dumps({'schema':1,'reports':reports},indent=2)+'\n')
    print('Typed CFG lifetime qualification: PASS',flush=True)
if __name__=='__main__':main()
