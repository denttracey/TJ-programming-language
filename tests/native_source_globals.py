#!/usr/bin/env python3
"""Public typed globals, strict default, static typing, namespace visibility and GC."""
import argparse, json, tempfile
from pathlib import Path
from native_strict_cfg_regression import BASE, run, detail

MODULE='''namespace state
public var count: int = 40
private var hidden = 7
public var visible: int = state::hidden + 1
public var zero: int
public var data: []int = [1,2,3]
fn advance(n: int) -> int:
    state::count += n
    return state::count + state::hidden
'''
PROGRAM='''import "state.tj" as st
struct State:
    count: int
    items: []int
var initial = st::count + 2
var emptyInt: int
var emptyFloat: float64
var emptyBool: bool
var emptyString: string
var emptyArray: []int
var emptyMap: map[string]int
var emptyBytes: bytes
var emptyBuffer: bytearray
var label: string = "first"
var values: map[string]int = {"a": 5}
var record: State = State{count: 7, items: [8,9]}
var payload: any = [1,2,3]
fn shadow(initial: int) -> int:
    var label = "local"
    return initial + len(label)
fn update():
    push(st::data,4)
    st::data[0] += 10
    values["a"] += 2
    record.count += 1
    push(record.items,10)
fn main():
    if emptyInt!=0 || emptyFloat!=0.0 || emptyBool || len(emptyString)!=0 || len(emptyArray)!=0 || len(emptyMap)!=0 || len(emptyBytes)!=0 || len(emptyBuffer)!=0 || st::visible!=8 || st::zero!=0:
        throw Error("Failure", "bad global default")
    emptyInt += 1
    push(emptyArray,emptyInt)
    emptyMap["first"] = emptyArray[0]
    if emptyMap["first"]!=1:
        throw Error("Failure", "bad inferred global mutation")
    println(initial, st::advance(2), shadow(9))
    update()
    println(st::data[0],len(st::data),values["a"],record.count,len(record.items))
    st::data = [20,21]
    values = {"b": 99}
    record = State{count: 42, items: []int{}}
    label = "second"
    payload = label
    println(st::data[0],values["b"],record.count,len(record.items),asType(payload,"string"))
println(st::count)
'''
EXPECTED=b'42 49 14\n11 4 7 8 3\n20 99 42 0 second\n42\n'
NEGATIVE={
 'private':('import "state.tj" as st\nfn main():\n    println(st::hidden)\n','private module symbol'),
 'wrong-type':('var count: int = 1\nfn main():\n    count = "wrong"\n','type mismatch'),
 'duplicate':('var count: int = 1\nvar count: int = 2\nfn main():\n    println(count)\n','already declared'),
 'no-nominal-default':('struct Item:\n    x: int\nvar item: Item\nfn main():\n    println(item.x)\n','requires an initializer'),
 'public-inferred':('namespace exported\npublic var item = 1\n','requires explicit type'),
 'private-type':('namespace exported\nprivate struct Item:\n    x: int\npublic var item: exported::Item = exported::Item{x:1}\n','exposes private module type'),
 'raw-internal':('fn main():\n    compilerModuleGlobalRead(0)\n','compiler-internal operation'),
 'forged-helper':('fn __tj_local_global_get_0() -> int:\n    return 1\n','reserved compiler identifier'),
}

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('compilers',nargs=2);p.add_argument('--report-json',type=Path,required=True);p.add_argument('--profiles',nargs='+',default=['O0','O1','O2','O3','Os']);a=p.parse_args()
    report={'schema':1,'reports':[],'pass':False}
    def save():a.report_json.write_text(json.dumps(report,indent=2)+'\n')
    # Default backend: deliberately contradictory old flags, no strict selector.
    env=dict(BASE,TJ_COMPILER_INTERNALS='0',TJ_COMPILER_EXTENDED_TYPED='0',TJ_COMPILER_RETAIN_TARGET='0',TJ_COMPILER_WORKERS='1')
    with tempfile.TemporaryDirectory(prefix='tj-source-globals-') as d:
        d=Path(d);(d/'state.tj').write_text(MODULE);source=d/'main.tj';source.write_text(PROGRAM)
        for compiler in a.compilers:
            c=str(Path(compiler).resolve(strict=True));row={'compiler':c,'profiles':[],'negative':[],'pass':False};report['reports'].append(row)
            for profile in a.profiles:
                ll=d/'source.ll';exe=d/'app';ll.unlink(missing_ok=True);exe.unlink(missing_ok=True)
                r=run([c,'emit-ir',source,'-'+profile,'-o',ll],env)
                result={'profile':profile,'emission':r.returncode==0 and ll.is_file() and 'text_imports=0 legacy_escape=0' in detail(r),'link':False,'runs':[]};row['profiles'].append(result)
                if not result['emission']:result['diagnostic']=detail(r);continue
                r=run(['sh','dist/scripts/link-native.sh','runtime/tj_runtime.c',ll,exe,'-'+profile],BASE)
                result['link']=r.returncode==0 and exe.is_file()
                if not result['link']:result['diagnostic']=detail(r);continue
                for mode in ('full','generational'):
                    for stress in ('0','1'):
                        r=run([exe],dict(BASE,TJ_GC_MODE=mode,TJ_GC_STRESS_EVERY=stress,TJ_REQUIRE_GC='1'))
                        result['runs'].append({'gc':mode,'stress':stress,'pass':r.returncode==0 and r.stdout==EXPECTED,'diagnostic':detail(r)})
                print(c,profile,'PASS' if all(x['pass'] for x in result['runs']) else 'FAIL',flush=True)
            for name,(src,want) in NEGATIVE.items():
                negative=d/(name+'.tj');negative.write_text(src);r=run([c,'check',negative],env)
                diagnostic=detail(r)
                rejected=want in diagnostic or (name=='forged-helper' and 'expected DEDENT, found ERROR' in diagnostic)
                row['negative'].append({'case':name,'pass':r.returncode!=0 and rejected,'diagnostic':diagnostic})
            row['pass']=all(x['emission'] and x['link'] and len(x['runs'])==4 and all(y['pass'] for y in x['runs']) for x in row['profiles']) and all(x['pass'] for x in row['negative']);save()
        r=run([a.compilers[0],'vm-run',source],env);report['vm_pass']=r.returncode==0 and r.stdout==EXPECTED;report['vm_diagnostic']=detail(r)
        report['pass']=report['vm_pass'] and all(x['pass'] for x in report['reports']);save()
    return 0 if report['pass'] else 1
if __name__=='__main__':raise SystemExit(main())
