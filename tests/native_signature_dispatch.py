#!/usr/bin/env python3
"""Exhaustively compare generated signature dispatch with the ABI manifest."""
import argparse,json,os,pathlib,subprocess,tempfile
root=pathlib.Path(__file__).resolve().parents[1]
p=argparse.ArgumentParser();p.add_argument('compilers',nargs='+');a=p.parse_args()
rows=json.loads((root/'runtime/builtins.json').read_text())
fixed=[];typed=[]
for r in rows:
    if not r.get('receiver') and not r['polymorphic']:
        fixed.append([r['name'],r['symbol'],r['returns'],*[('!' if r.get('strict') else '')+x for x in r['params']]])
    if (not r.get('special') and not r['polymorphic']) or r['name'] in {'mapHas','mapGet','mapKeys','iterationSequence','sequenceLen','push','bytearray','print','println','printError','isType'}:
        params=([r['receiver']] if r.get('receiver') else [])+r['params']
        if r['name']=='push':params=['array','element']
        if r['name']=='bytearray':params=['int?']
        typed.append([r['name'],r['symbol'],r['returns'],*params])
# If a manifest row has multiple entries, the first exact match defines lookup.
def unique(records):
    out={}
    for row in records:out.setdefault(row[0],row)
    return list(out.values())
fixed=unique(fixed);typed=unique(typed)
q=lambda x:json.dumps(x,ensure_ascii=False)
root.joinpath('verification').mkdir(exist_ok=True)
with tempfile.TemporaryDirectory(prefix='signatures-',dir=root/'verification') as temp:
    work=pathlib.Path(temp);src=work/'test.tj';exe=work/'test'
    source='''import "../../selfhost/builtins"
import "../../selfhost/ir/model"
fn check(rows: [][]string, typed: bool, catalog: map[string][]string):
    for row in rows:
        var got: []string=[]string{}
        if typed:
            got=sirRuntimeSpec(row[0])
        else:
            got=fixedBuiltinSpec(row[0])
        if len(got)!=len(row)-1:
            throw Error("Failure", "signature length: "+row[0])
        var i=0
        while i<len(got):
            if got[i]!=row[i+1]:
                throw Error("Failure", "signature value: "+row[0])
            i+=1
        if typed:
            let shared=catalog[row[0]]
            if len(shared)!=len(got):
                throw Error("Failure", "catalog length: "+row[0])
            var j=0
            while j<len(shared):
                if shared[j]!=got[j]:
                    throw Error("Failure", "catalog value: "+row[0])
                j+=1
        got[0]="mutated"
        if typed:
            got=sirRuntimeSpec(row[0])
        else:
            got=fixedBuiltinSpec(row[0])
        if got[0]!=row[1]:
            throw Error("Failure", "signature storage alias: "+row[0])
fn main():
    let catalog=sirBuildRuntimeCatalog()
    if !compilerSealGraph(catalog):
        throw Error("Failure", "catalog seal failed")
    var rejected=false
    try:
        catalog["mapInt"][0]="mutated"
    catch err:
        rejected=true
    if !rejected:
        throw Error("Failure", "sealed catalog mutation accepted")
'''
    for name,records in [('fixed',fixed),('typed',typed)]:
        # Small batches avoid imposing a large literal on the compiler.
        for start in range(0,len(records),24):
            source+='    check('+q(records[start:start+24])+', '+('true' if name=='typed' else 'false')+', catalog)\n'
    source+='''    for missing in ["", "not_a_builtin", "mapInx", "mapIné", "compilerPackedget", "lenX"]:
        if len(fixedBuiltinSpec(missing))!=0 || len(sirRuntimeSpec(missing))!=0:
            throw Error("Failure", "unknown signature accepted: "+missing)
    println("Signature dispatch: PASS")
'''
    src.write_text(source)
    env={k:v for k,v in os.environ.items() if k in ("TJ_CACHE_DIR", "TJ_BUILD_SCRIPTS_ROOT") or not k.startswith('TJ_')};env.update(TJ_PATH=str(root),TJ_COMPILER_INTERNALS='1',TJ_COMPILER_BACKEND='strict',TJ_COMPILER_WORKERS='1')
    for c in a.compilers:
        subprocess.run([str(pathlib.Path(c).resolve()),'build',str(src),'-O3','-o',str(exe)],cwd=root,env=env,check=True,timeout=300)
        for gc in ('full','generational'):
            r=subprocess.run([str(exe)],cwd=root,env=dict(env,TJ_GC_MODE=gc,TJ_GC_STRESS_EVERY='17'),capture_output=True,text=True,timeout=180)
            assert r.returncode==0 and r.stdout.strip()=='Signature dispatch: PASS',(c,gc,r.returncode,r.stdout,r.stderr)
            print(f'{c} {gc}: {len(fixed)} fixed, {len(typed)} typed signatures; unknowns, private return storage and sealed catalog PASS',flush=True)
