#!/usr/bin/env python3
"""Bounded interprocedural private aggregate expansion, aliasing and fail-closed paths."""
import argparse,itertools,json,os,pathlib,tempfile
from native_direct_fields import run,profile,ROOT
from native_scalar_constructors import body
FIXTURE='''struct Pair:
    x:int
    y:int
struct Mixed:
    pair:Pair
    f:float
    ok:bool
fn makePair(x:int,y:int)->Pair:
    return Pair{x:x,y:y}
fn bump(p:Pair,delta:int)->Pair:
    p.x=p.x+delta
    return p
fn readPair(p:Pair)->int:
    return p.x+p.y
fn relay(x:int)->Pair:
    let p=makePair(x,3)
    return bump(p,4)
fn nested(x:int)->int:
    let p=makePair(x,3)
    let q=bump(p,4)
    return readPair(q)+p.x
fn throughFactory(x:int)->int:
    let p=relay(x)
    return readPair(p)
fn makeMixed(x:int,f:float,b:bool)->Mixed:
    return Mixed{pair:makePair(x,2),f:f,ok:b}
fn mixed(x:int,f:float,b:bool)->int:
    let p=makeMixed(x,f,b)
    let q=bump(p.pair,1)
    return readPair(q)+p.pair.x
fn mixedFloat(x:int,f:float,b:bool)->float:
    let p=makeMixed(x,f,b)
    return p.f+1.0
fn mixedBool(x:int,f:float,b:bool)->bool:
    let p=makeMixed(x,f,b)
    return p.ok
fn escape(x:int)->Pair:
    return makePair(x,2)
fn opaque(p:Pair,flag:bool)->Pair:
    if flag:
        p.x=p.x+1
    return p
fn fallback(x:int,flag:bool)->int:
    let p=makePair(x,2)
    let q=opaque(p,flag)
    return q.x+p.x
fn recursive(p:Pair)->Pair:
    return recursive(p)
fn recursionBoundary(x:int)->int:
    let p=makePair(x,2)
    return recursive(p).x
fn main():
    if nested(5)!=21 || throughFactory(5)!=12 || mixed(5,1.5,true)!=14 || mixedFloat(5,1.5,true)!=2.5 || !mixedBool(5,1.5,true) || mixedBool(5,1.5,false) || escape(6).x!=6 || fallback(7,true)!=16 || fallback(7,false)!=14:
        throw Error("Failure", "bad private aggregate call")
    println("Private aggregate calls: PASS")
'''
def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('compilers',nargs='+');p.add_argument('--report-json',type=pathlib.Path);a=p.parse_args()
    env={k:v for k,v in os.environ.items() if k == 'TJ_BUILD_SCRIPTS_ROOT' or not k.startswith('TJ_') or k in ("TJ_CACHE_DIR", "TJ_BUILD_SCRIPTS_ROOT")};env.update(TJ_PATH=str(ROOT),TJ_COMPILER_INTERNALS='1',TJ_COMPILER_BACKEND='strict',TJ_COMPILER_WORKERS='1')
    reports=[]
    with tempfile.TemporaryDirectory(prefix='tj-private-aggregate-') as td:
        work=pathlib.Path(td);src=work/'fixture.tj';src.write_text(FIXTURE)
        for ci,c in enumerate(a.compilers):
            c=pathlib.Path(c).resolve();rows={}
            for typed,expanded in itertools.product(('0','1'),repeat=2):
                mode=f'typed={typed},expanded={expanded}';ll=work/f'{ci}-{typed}-{expanded}.ll';exe=ll.with_suffix('')
                settings=dict(env,TJ_COMPILER_SCALAR_CONSTRUCTOR_IR=typed,TJ_COMPILER_SCALAR_FIELD_IR=typed,TJ_COMPILER_PRIVATE_AGGREGATE_CALLS=expanded)
                run([c,'emit-ir',src,'-O3','-o',ll],settings)
                ir=ll.read_text()
                for name in ('nested','throughFactory','mixed','mixedFloat','mixedBool'):
                    f=body(ir,name)
                    if expanded=='1':
                        for token in ('call ptr @tj_struct_direct(','call ptr @tj_struct_fixed(','call ptr @tj_fn_makePair(','call ptr @tj_fn_relay(','call ptr @tj_fn_makeMixed(','call ptr @tj_fn_bump(','call i64 @tj_fn_readPair(','call ptr @tj_int(','call ptr @tj_float(','call ptr @tj_bool(','store ptr %sir.v'):
                            assert token not in f,(c,name,token,f)
                        assert '@tj_gc_poll()' in f and 'i64 0)' in f,(c,name,f)
                    else:
                        assert any(token in f for token in ('@tj_fn_makePair(','@tj_fn_relay(','@tj_fn_makeMixed(')),(c,name,f)
                for name,token in [('escape','@tj_fn_makePair('),('fallback','@tj_fn_opaque('),('recursionBoundary','@tj_fn_recursive(')]:
                    assert token in body(ir,name),(c,name,token,body(ir,name))
                run(['sh','dist/scripts/link-native.sh','runtime/tj_runtime.c',ll,exe,'-O3'],env)
                for gc,stress in itertools.product(('full','generational'),('1','5')):
                    run([exe],dict(env,TJ_GC_MODE=gc,TJ_GC_STRESS_EVERY=stress),'Private aggregate calls: PASS')
                prof=profile(run([exe],dict(env,TJ_GC_MODE='full',TJ_ALLOC_SITE_PROFILE='1'),'Private aggregate calls: PASS').stderr)
                rows[mode]={'profile':prof,'executions':4}
                print(f'{c}: {mode}: 4/4 PASS; managed requests={prof["requests"]}',flush=True)
            for typed in ('0','1'):
                assert rows[f'typed={typed},expanded=1']['profile']['requests']<rows[f'typed={typed},expanded=0']['profile']['requests'],(c,rows)
            reports.append({'compiler':str(c),'modes':rows})
    if a.report_json:a.report_json.write_text(json.dumps({'schema':1,'reports':reports},indent=2)+'\n')
    print('Private aggregate call qualification: PASS',flush=True)
if __name__=='__main__':main()
