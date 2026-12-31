#!/usr/bin/env python3
"""First-class mixed constructors, private scalar replacement and scoped null reuse."""
import argparse,itertools,json,os,pathlib,re,tempfile
from native_direct_fields import run,profile,ROOT
FIXTURE='''struct Pair:
    a: int
    b: bool
    f: float
    text: string
struct Counter:
    a: int
    b: int
class Triple:
    a: int
    b: int
    c: string
    fn init(self, x: int, s: string):
        self.a=x
        self.b=x+1
        self.c=s
fn makePair(x: int, text: string) -> Pair:
    return Pair{a:x,b:true,f:3.5,text:text}
fn makeClass(x: int, s: string) -> Triple:
    return Triple(x,s)
fn bump(p: Counter, x: int) -> int:
    p.a=x
    return p.a+p.b
fn local(x: int) -> int:
    let p=Counter{a:x,b:7}
    return bump(p,x+1)
fn escape(p: Counter) -> Counter:
    return p
fn escaping(x: int) -> Counter:
    let p=Counter{a:x,b:7}
    return escape(p)
fn loopLocal(n: int) -> int:
    var i=0
    var total=0
    while i<n:
        let p=escaping(i)
        total+=p.a+p.b
        i+=1
    return total
fn main():
    let p=makePair(-17,"retained")
    let t=makeClass(43,"class reference")
    let e=escaping(21)
    if p.a != -17 || !p.b || p.f != 3.5 || p.text != "retained" || local(11)!=19 || t.a!=43 || t.b!=44 || t.c!="class reference" || e.a!=21 || e.b!=7 || loopLocal(10)!=115:
        throw "constructor mismatch"
    println("Typed constructor: PASS")
'''
FLAGS=('TJ_COMPILER_SCALAR_CONSTRUCTOR_IR','TJ_COMPILER_SCALAR_FIELD_IR','TJ_COMPILER_DIRECT_FIELDS','TJ_COMPILER_CLASS_NULL_REUSE','TJ_COMPILER_LOOP_ROOT_LIFETIME')
MODES={'baseline':'00000','constructor':'10000','typed':'11000','null-reuse':'00010','all':'11110','loop-lifetime':'11111'}
def body(ir,name):
    m=re.search(r'^define [^\n]*@tj_fn_'+name+r'\([^\n]*\).*?\n}',ir,re.M|re.S)
    assert m,name
    return m[0]
def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('compilers',nargs='+');p.add_argument('--report-json',type=pathlib.Path);a=p.parse_args()
    env={k:v for k,v in os.environ.items() if k == 'TJ_BUILD_SCRIPTS_ROOT' or not k.startswith('TJ_') or k in ("TJ_CACHE_DIR", "TJ_BUILD_SCRIPTS_ROOT")};env.update(TJ_PATH=str(ROOT),TJ_COMPILER_INTERNALS='1',TJ_COMPILER_BACKEND='strict',TJ_COMPILER_WORKERS='1')
    reports=[]
    with tempfile.TemporaryDirectory(prefix='tj-typed-constructors-') as td:
        work=pathlib.Path(td);src=work/'fixture.tj';src.write_text(FIXTURE)
        for ci,c in enumerate(a.compilers):
            c=pathlib.Path(c).resolve();record={'compiler':str(c),'modes':{}};loop_clears={}
            for mode,bits in MODES.items():
                ll=work/f'{ci}-{mode}.ll';exe=work/f'{ci}-{mode}';settings=dict(env,**dict(zip(FLAGS,bits)))
                run([c,'emit-ir',src,'-O3','-o',ll],settings)
                ir=ll.read_text();ctor=body(ir,'makePair');cls=body(ir,'makeClass');local=body(ir,'local');escaping=body(ir,'escaping')
                assert ('call ptr @tj_struct_direct(' in ctor)==(bits[0]=='1'),(c,mode,ctor)
                if bits[0]=='1':
                    assert not re.search(r'call ptr @tj_(int|float|bool)\(',ctor), (c,mode,ctor)
                    assert 'call ptr @tj_struct_direct(' in escaping,(c,mode,escaping)
                if mode in ('typed','all','loop-lifetime'):
                    assert not re.search(r'call ptr @tj_(struct_direct|struct_fixed|int)\(',local),(c,mode,local)
                    assert 'call i64 @tj_fn_bump(' not in local,(c,mode,local)
                loop_clears[mode]=len(re.findall(r'store ptr null, ptr %sir.root\.',body(ir,'loopLocal')))
                nulls=cls.count('call ptr @tj_null(')
                assert nulls==(1 if bits[3]=='1' else 3),(c,mode,nulls,cls)
                run(['sh','dist/scripts/link-native.sh','runtime/tj_runtime.c',ll,exe,'-O3'],env)
                for gc,raw in itertools.product(('full','generational'),('0','1')):
                    run([exe],dict(env,TJ_GC_MODE=gc,TJ_UNBOXED_FIELDS=raw,TJ_GC_STRESS_EVERY='1'),'Typed constructor: PASS')
                prof=profile(run([exe],dict(env,TJ_GC_MODE='full',TJ_ALLOC_SITE_PROFILE='1'),'Typed constructor: PASS').stderr)
                record['modes'][mode]={'flags':dict(zip(FLAGS,bits)),'null_calls':nulls,'loop_root_clears':loop_clears[mode],'profile':prof,'executions':4}
                print(f'{c}: {mode}: 4/4 PASS; null calls={nulls}; managed allocations={prof["requests"]}',flush=True)
            rows=record['modes']
            # Null is a static singleton: the IR still eliminates two calls,
            # but those calls never request managed memory.
            baseline=rows['baseline']['profile'];reuse=rows['null-reuse']['profile']
            assert reuse['requests']==baseline['requests'] and reuse['bytes']==baseline['bytes'],(c,rows)
            assert all(site['function']!='tj_null' for row in rows.values() for site in row['profile']['sites']),(c,rows)
            assert rows['all']['profile']['requests']<rows['baseline']['profile']['requests'],(c,rows)
            assert loop_clears['loop-lifetime']>loop_clears['all'],(c,loop_clears)
            reports.append(record)
    if a.report_json:a.report_json.write_text(json.dumps({'schema':1,'reports':reports},indent=2)+'\n')
    print('Typed constructor qualification: PASS',flush=True)
if __name__=='__main__':main()
