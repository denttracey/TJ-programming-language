#!/usr/bin/env python3
"""Prove native aggregate calls remain calls, with scalar input/output ABI and GC parity."""
import argparse,itertools,json,os,pathlib,re,tempfile
from native_direct_fields import run,profile,ROOT
from native_scalar_constructors import body
FIXTURE='struct Mixed:\n    i:int\n    f:float\n    b:bool\nfn makeMixed(i:int,f:float,b:bool)->Mixed:\n    return Mixed{i:i,f:f,b:b}\nfn readI(m:Mixed,x:int)->int:\n    return m.i+x\nfn readF(m:Mixed)->float:\n    return m.f\nfn readB(m:Mixed)->bool:\n    return m.b\nfn useI(i:int,f:float,b:bool)->int:\n    let m=makeMixed(i,f,b)\n    return readI(m,2)\nfn useF(i:int,f:float,b:bool)->float:\n    let m=makeMixed(i,f,b)\n    return readF(m)\nfn useB(i:int,f:float,b:bool)->bool:\n    let m=makeMixed(i,f,b)\n    return readB(m)\nfn choose(m:Mixed,flag:bool)->int:\n    if flag:\n        return m.i+2\n    return m.i-3\nfn loopRead(m:Mixed,n:int)->int:\n    var i=0\n    var sum=0\n    while i<n:\n        sum+=m.i+i\n        i+=1\n    return sum\nfn useChoose(i:int,flag:bool)->int:\n    let m=makeMixed(i,1.5,true)\n    return choose(m,flag)\nfn useLoop(i:int,n:int)->int:\n    let m=makeMixed(i,1.5,true)\n    return loopRead(m,n)\nfn copyMixed(m:Mixed)->Mixed:\n    return Mixed{i:m.i+1,f:m.f,b:m.b}\nfn useCopy(i:int,f:float,b:bool)->int:\n    let m=makeMixed(i,f,b)\n    let p=copyMixed(m)\n    return readI(p,2)+m.i\nfn same(m:Mixed)->Mixed:\n    return m\nfn mutate(m:Mixed,flag:bool)->int:\n    if flag:\n        m.i=m.i+1\n    return m.i\nfn fallback(i:int,flag:bool)->int:\n    let m=makeMixed(i,1.5,true)\n    let alias=m\n    let r=mutate(m,flag)\n    return r+alias.i\nfn escape(i:int)->Mixed:\n    return makeMixed(i,1.5,true)\nfn main():\n    if useChoose(7,true)!=9 || useChoose(7,false)!=4 || useLoop(5,4)!=26 || useLoop(5,0)!=0 || useCopy(4,1.5,true)!=11 || fallback(7,true)!=16 || fallback(7,false)!=14 || escape(9).i!=9 || same(escape(8)).i!=8 || useI(5,1.25,true)!=7 || useF(5,-2.5,true)!=-2.5 || !useB(5,1.5,true) || useB(5,1.5,false):\n        throw Error("Failure", "bad native aggregate")\n    println("Native aggregate ABI: PASS")\n'

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('compilers',nargs='+');p.add_argument('--report-json',type=pathlib.Path);a=p.parse_args()
    env={k:v for k,v in os.environ.items() if k == 'TJ_BUILD_SCRIPTS_ROOT' or not k.startswith('TJ_') or k in ("TJ_CACHE_DIR", "TJ_BUILD_SCRIPTS_ROOT")};env.update(TJ_PATH=str(ROOT),TJ_COMPILER_INTERNALS='1',TJ_COMPILER_BACKEND='strict',TJ_COMPILER_WORKERS='1')
    reports=[]
    with tempfile.TemporaryDirectory(prefix='tj-native-aggregate-abi-') as td:
        work=pathlib.Path(td);src=work/'fixture.tj';src.write_text(FIXTURE)
        for ci,c in enumerate(a.compilers):
            c=pathlib.Path(c).resolve();rows={}
            for typed,abi in itertools.product(('0','1'),repeat=2):
                mode=f'typed={typed},abi={abi}';ll=work/f'{ci}-{typed}-{abi}.ll';exe=ll.with_suffix('')
                settings=dict(env,TJ_COMPILER_SCALAR_CONSTRUCTOR_IR=typed,TJ_COMPILER_SCALAR_FIELD_IR=typed,TJ_COMPILER_PRIVATE_AGGREGATE_CALLS='0',TJ_COMPILER_NATIVE_AGGREGATE_ABI=abi)
                run([c,'emit-ir',src,'-O3','-o',ll],settings)
                ir=ll.read_text();prefix='__tj_native_aggregate_';call_count=0
                if abi=='1':
                    for caller,callee in [('useI','readI'),('useF','readF'),('useB','readB'),('useChoose','choose'),('useLoop','loopRead'),('useCopy','copyMixed')]:
                        f=body(ir,caller)
                        for target in ('makeMixed',callee):
                            assert re.search(r'call (?:i1|i64|double) @tj_fn_'+prefix+target+r'\(',f),(c,caller,target,f)
                            call_count+=1
                        assert not re.search(r'call ptr @tj_(?:struct_direct|struct_fixed|int|float|bool)\(',f),(c,caller,f)
                        assert 'i64 0)' in f and 'store ptr %sir.v' not in f,(c,caller,f)
                    factory=body(ir,prefix+'makeMixed');copy=body(ir,prefix+'copyMixed')
                    for f in (factory,copy):
                        assert f.startswith('define internal i1 ') and f.count('ptr %arg')>=2 and 'store double ' in f and 'store i64 ' in f,(c,f)
                        assert 'call ptr @tj_' not in f,(c,f)
                    assert 'br i1' in body(ir,prefix+'choose') and 'br i1' in body(ir,prefix+'loopRead')
                    assert '@tj_gc_poll()' in body(ir,prefix+'loopRead')
                    for rejected in ('same','mutate','escape'):
                        assert '@tj_fn_'+prefix+rejected+'(' not in ir,(c,rejected)
                    assert '@tj_fn_mutate(' in body(ir,'fallback') and '@tj_fn_makeMixed(' in body(ir,'escape')
                else:
                    assert '@tj_fn_'+prefix not in ir,(c,mode)
                run(['sh','dist/scripts/link-native.sh','runtime/tj_runtime.c',ll,exe,'-O3'],env)
                for gc,stress in itertools.product(('full','generational'),('1','5')):
                    run([exe],dict(env,TJ_GC_MODE=gc,TJ_GC_STRESS_EVERY=stress),'Native aggregate ABI: PASS')
                prof=profile(run([exe],dict(env,TJ_GC_MODE='full',TJ_ALLOC_SITE_PROFILE='1'),'Native aggregate ABI: PASS').stderr)
                rows[mode]={'profile':prof,'executions':4,'required_private_calls':call_count}
                print(f'{c}: {mode}: 4/4 PASS; managed requests={prof["requests"]}; native call assertions={call_count}',flush=True)
            for typed in ('0','1'):
                assert rows[f'typed={typed},abi=1']['profile']['requests']<rows[f'typed={typed},abi=0']['profile']['requests'],(c,rows)
            reports.append({'compiler':str(c),'modes':rows})
    if a.report_json:a.report_json.write_text(json.dumps({'schema':1,'reports':reports},indent=2)+'\n')
    print('Private native aggregate ABI qualification: PASS',flush=True)
if __name__=='__main__':main()
