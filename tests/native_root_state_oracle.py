#!/usr/bin/env python3
"""Independent state-space oracle for native physical root-slot interference."""
import argparse, json, random, tempfile
from pathlib import Path
from native_strict_cfg_regression import BASE, STRICT, ROOT, run, detail

def oracle(blocks, slots):
    todo=[(0,0)]; seen=set()
    while todo:
        b,live=todo.pop()
        if (b,live) in seen: continue
        seen.add((b,live))
        clears,targets=blocks[b]
        for value,store in [(b,True)]+[(v,False) for v in clears]:
            if any(v!=value and slot==slots[value] and live&(1<<v) for v,slot in enumerate(slots)):
                return False
            if store: live|=1<<value
            else: live&=~(1<<value)
        todo.extend((target,live) for target in targets)
    return True

SOURCE='''import "MODEL"
fn main():
    var count=0
    for line in split(readBytes("DATA").decode(),"\\n"):
        if line=="":
            continue
        let parts=split(line,";")
        let n=parseInt(parts[0])
        let width=parseInt(parts[1])
        let expected=parts[2]=="1"
        let slots=[]int{}
        let params=[]string{}
        for item in split(parts[3],","):
            push(slots,parseInt(item))
            push(params,"string")
        let f=sirNew("oracle",params,"i64",sirEmptyRegistry())
        var b=1
        while b<n:
            sirAddBlock(f)
            b+=1
        b=0
        while b<n:
            sirEmitCode(f,b,"void",sirOpRoot(),"",[b])
            let block=split(parts[4+b],":")
            for item in split(block[0],","):
                if item!="":
                    sirEmitCode(f,b,"void",sirOpRootClear(),"",[parseInt(item)])
            let targets=[]int{}
            for item in split(block[1],","):
                push(targets,parseInt(item))
            var kind="br"
            if len(targets)==2:
                kind="cond"
            f.blocks[b].end=SIRTerminator{kind:kind,value:-1,targets:targets}
            b+=1
        if sirVerifyPhysicalRootLayout(f,SIRRootLayout{slots:slots,count:width})!=expected:
            throw Error("Failure", "independent root oracle case "+intToString(count))
        count+=1
    println("Root-state oracle: "+intToString(count)+" PASS")
'''

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('compilers',nargs=2);p.add_argument('--report-json',type=Path,required=True);a=p.parse_args()
    rng=random.Random(20261129); lines=[]; accepts=0
    for _ in range(500):
        n=rng.randrange(2,7); width=rng.randrange(1,n+1); slots=list(range(width))+[rng.randrange(width) for _ in range(n-width)];blocks=[]
        for b in range(n):
            blocks.append(([rng.randrange(n) for _ in range(rng.randrange(4))], [b+1,rng.randrange(n)] if b<n-1 else [rng.randrange(n)]))
        expected=oracle(blocks,slots);accepts+=expected
        lines.append(';'.join([str(n),str(width),str(int(expected)),','.join(map(str,slots))]+[','.join(map(str,c))+':'+','.join(map(str,t)) for c,t in blocks]))
    rows=[]
    with tempfile.TemporaryDirectory(prefix='tj-root-oracle-') as tmp:
        d=Path(tmp); data=d/'cases.txt';data.write_text('\n'.join(lines)+'\n');src=d/'oracle.tj';src.write_text(SOURCE.replace('MODEL',str(ROOT/'selfhost/ir/model')).replace('DATA',str(data)));exe=d/'oracle'
        for compiler in a.compilers:
            c=Path(compiler).resolve(strict=True)
            r=run([c,'build',src,'-O3','-o',exe],STRICT); row={'compiler':str(c),'runs':[],'pass':False};rows.append(row)
            if r.returncode:row['diagnostic']=detail(r);continue
            for gc in ('full','generational'):
                r=run([exe],dict(BASE,TJ_GC_MODE=gc,TJ_REQUIRE_GC='1',TJ_GC_STRESS_EVERY='100'))
                ok=r.returncode==0 and r.stdout==b'Root-state oracle: 500 PASS\n';row['runs'].append({'gc':gc,'pass':ok,'diagnostic':detail(r)});print(c,gc,detail(r),flush=True)
            row['pass']=all(x['pass'] for x in row['runs'])
    ok=all(r['pass'] for r in rows);a.report_json.write_text(json.dumps({'cases':500,'oracle_accepts':accepts,'oracle_rejects':500-accepts,'rows':rows,'pass':ok},indent=2)+'\n');return 0 if ok else 1
if __name__=='__main__':raise SystemExit(main())
