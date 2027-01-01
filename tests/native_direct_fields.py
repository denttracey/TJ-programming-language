#!/usr/bin/env python3
"""Both compilers, scalar ABI fusion, GC and allocation-site parity; no timing assertions."""
import argparse,itertools,os,pathlib,re,subprocess,tempfile,hashlib,json,statistics,time
ROOT=pathlib.Path(__file__).resolve().parents[1]
FIXTURE='''struct Payload:
    n: int
    f: float
    b: bool
    text: string
fn create(i: int, x: float, yes: bool) -> Payload:
    return Payload{n:i, f:x, b:yes, text:"retained"}
fn mutate(p: Payload, n: int, f: float, b: bool):
    p.n=n
    p.f=f
    p.b=b
fn escape(n: int) -> any:
    return n
fn main():
    let p=create(7,2.5,true)
    let alias=p
    mutate(p,-99,3.5,false)
    if alias.n != -99 || p.f != 3.5 || p.b || p.text != "retained" || escape(31)!=31:
        throw "direct scalar fields mismatch"
    println("Direct fields: PASS")
'''
def run(args,env,expect=None):
    r=subprocess.run(list(map(str,args)),cwd=ROOT,env=env,capture_output=True,text=True,timeout=180)
    assert r.returncode==0,(args,r.returncode,r.stdout,r.stderr[-8000:])
    if expect is not None: assert r.stdout.strip()==expect,(args,r.stdout,r.stderr[-8000:])
    return r

def profile(stderr):
    rows=[dict(line=int(l),function=f,requests=int(n),bytes=int(b)) for l,f,n,b in re.findall(r'^TJ alloc site line=(\d+) function=(\w+) requests=(\d+) bytes=(\d+)$',stderr,re.M)]
    m=re.search(r'^TJ alloc site total requests=(\d+) bytes=(\d+)$',stderr,re.M)
    assert m and rows,stderr[-4000:]
    total={'requests':int(m[1]),'bytes':int(m[2])}
    assert all(sum(x[k] for x in rows)==total[k] for k in total)
    return dict(total,sites=rows)

def main():
    p=argparse.ArgumentParser();p.add_argument('compilers',nargs='+');p.add_argument('--benchmark',action='store_true');p.add_argument('--report-json',type=pathlib.Path);a=p.parse_args()
    env={k:v for k,v in os.environ.items() if k == 'TJ_BUILD_SCRIPTS_ROOT' or not k.startswith('TJ_') or k in ("TJ_CACHE_DIR", "TJ_BUILD_SCRIPTS_ROOT")};env.update(TJ_PATH=str(ROOT),TJ_COMPILER_INTERNALS='1',TJ_COMPILER_BACKEND='strict',TJ_COMPILER_WORKERS='1')
    reports=[]
    with tempfile.TemporaryDirectory(prefix='tj-direct-fields-') as td:
        work=pathlib.Path(td);src=work/'fixture.tj';src.write_text(FIXTURE)
        unit=work/'unit';libs=['-lm','-ldl'] if os.uname().sysname=='Linux' else ['-lm']
        run(['clang','-O1','-pthread',ROOT/'tests/native_direct_fields_unit.c','-o',unit,*libs],env)
        for gc,parallel,compact,precise in itertools.product(('full','generational'),('serial','parallel'),('0','1'),('0','1')):
            r=run([unit,parallel],dict(env,TJ_GC_MODE=gc,TJ_COMPACT_VALUES=compact,TJ_GC_PRECISE=precise,TJ_ALLOC_SITE_PROFILE='1'),'Direct field unit: PASS');profile(r.stderr)
        print('Direct field runtime: 16/16 PASS, compact precise constructors allocate one object; 3000 raw updates allocate zero objects',flush=True)
        for ci,c in enumerate(a.compilers):
            c=pathlib.Path(c).resolve();executables=[];profiles=[]
            for raw in ('0','1'):
                ll=work/f'{ci}-{raw}.ll';exe=work/f'{ci}-{raw}';settings=dict(env,TJ_COMPILER_DIRECT_FIELDS=raw,TJ_COMPILER_SCALAR_CONSTRUCTOR_IR="0",TJ_COMPILER_SCALAR_FIELD_IR="0")
                run([c,'emit-ir',src,'-O3','-o',ll],settings)
                ir=ll.read_text()
                for target in ('tj_struct_direct','tj_field_set_int_raw','tj_field_set_float_raw','tj_field_set_bool_raw'):
                    assert bool(re.search(r'call [^\n]*@'+target+r'\(',ir))==(raw=='1'),(c,target,raw)
                if raw=='1':
                    assert ir.count('; TJ direct field scalar box omitted')>=6
                    body=ir.split('@tj_fn_escape(',1)[1].split('\n}',1)[0];assert 'call ptr @tj_int(' in body
                run(['sh','dist/scripts/link-native.sh','runtime/tj_runtime.c',ll,exe,'-O3'],env)
                for gc,rt in itertools.product(('full','generational'),('0','1')):
                    run([exe],dict(env,TJ_GC_MODE=gc,TJ_UNBOXED_FIELDS=rt,TJ_GC_STRESS_EVERY='1'),'Direct fields: PASS')
                r=run([exe],dict(env,TJ_GC_MODE='full',TJ_ALLOC_SITE_PROFILE='1'),'Direct fields: PASS');profiles.append(profile(r.stderr))
                executables.append(exe)
            assert profiles[1]['requests']<profiles[0]['requests'],(c,profiles)
            print(f'{c}: direct IR, escaping-box rejection, 8/8 GC executions; fixture allocations {profiles[0]["requests"]} -> {profiles[1]["requests"]}',flush=True)
            # Explicit typed IR must work independently of the late box fusion.
            # Test both legacy constructors and direct constructors with scalar setters.
            for raw in ('0','1'):
                ll=work/f'{ci}-scalar-{raw}.ll';exe=work/f'{ci}-scalar-{raw}'
                run([c,'emit-ir',src,'-O3','-o',ll],dict(env,TJ_COMPILER_DIRECT_FIELDS=raw,TJ_COMPILER_SCALAR_FIELD_IR='1',TJ_COMPILER_SCALAR_CONSTRUCTOR_IR="0"))
                ir=ll.read_text();mutate=ir.split('@tj_fn_mutate(',1)[1].split('\n}',1)[0]
                for target in ('tj_field_set_int_raw','tj_field_set_float_raw','tj_field_set_bool_raw'):
                    assert re.search(r'call void @'+target+r'\(',mutate),(c,target)
                assert not re.search(r'call ptr @tj_(int|float|bool)\(',mutate), (c,mutate)
                assert bool(re.search(r'call ptr @tj_struct_direct\(',ir))==(raw=='1')
                run(['sh','dist/scripts/link-native.sh','runtime/tj_runtime.c',ll,exe,'-O3'],env)
                for gc,rt in itertools.product(('full','generational'),('0','1')):
                    run([exe],dict(env,TJ_GC_MODE=gc,TJ_UNBOXED_FIELDS=rt,TJ_GC_STRESS_EVERY='1'),'Direct fields: PASS')
            print(f'{c}: explicit scalar field IR, independent and combined with direct construction: 8/8 PASS',flush=True)
            record={'compiler':str(c),'fixture_profiles':profiles,'scalar_ir_executions':8}
            if a.benchmark:
                churn=[];n=200000;expected=str(2*n*(n-1)+7*n)
                for raw in ('0','1'):
                    ll=work/f'churn-{ci}-{raw}.ll';exe=work/f'churn-{ci}-{raw}'
                    run([c,'emit-ir',ROOT/'bench/scoreboard/churn.tj','-O2','-o',ll],dict(env,TJ_COMPILER_DIRECT_FIELDS=raw,TJ_COMPILER_SCALAR_CONSTRUCTOR_IR="0",TJ_COMPILER_SCALAR_FIELD_IR="0"));run(['sh','dist/scripts/link-native.sh','runtime/tj_runtime.c',ll,exe,'-O2'],env);churn.append(exe)
                assert b'call ptr @tj_struct_direct(' in (work/f'churn-{ci}-1.ll').read_bytes()
                record['churn']={}
                for gc in ('full','generational'):
                    settings=dict(env,TJ_GC_MODE=gc,TJ_GC_NURSERY_BYTES='33554432');times=[[],[]];prof=[]
                    for exe in churn:run([exe,n],settings,expected)
                    for trial in range(5):
                        for i in ((0,1) if trial%2==0 else (1,0)):
                            t=time.perf_counter();run([churn[i],n],settings,expected);times[i].append((time.perf_counter()-t)*1000)
                    for exe in churn:prof.append(profile(run([exe,n],dict(settings,TJ_ALLOC_SITE_PROFILE='1'),expected).stderr))
                    assert prof[1]['requests']<prof[0]['requests']
                    record['churn'][gc]={'trials_ms':times,'median_ms':list(map(statistics.median,times)),'profiles':prof,'checksum':expected}
                    print(f'{c} {gc}: churn ms {record["churn"][gc]["median_ms"]}; requests {prof[0]["requests"]}->{prof[1]["requests"]}',flush=True)
            reports.append(record)
    if a.report_json:a.report_json.write_text(json.dumps({'schema':1,'reports':reports},indent=2)+'\n')
    print('Direct field qualification: PASS',flush=True)
if __name__=='__main__':main()
