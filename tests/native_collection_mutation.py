#!/usr/bin/env python3
"""Ordered map deletion, typed array removal, generic sort, and snapshot safety."""
import argparse
import re
import tempfile
from pathlib import Path
from native_elif_only import BASE, MODES, require, run, direct

SOURCE = """struct Record:
    value:int
fn main():
    let m:map[string]int={"x":1,"y":2,"z":3}
    let snap=mapKeys(m)
    println(mapDelete(m,"y"),mapDelete(m,"y"),len(m),mapKeys(m),snap)
    m["y"]=4
    println(mapKeys(m),mapGet(m,"y",0))
    for key in m:
        let removed=mapDelete(m,key)
    println(len(m),mapGet(m,"x",9))
    let a:[]int=[1,2,3]
    println(removeAt(a,1),pop(a),a)
    push(a,6)
    println(a)
    let f:[]float64=[1.25,2.5]
    println(pop(f),removeAt(f,0),len(f))
    let b:[]bool=[true,false]
    println(pop(b),pop(b))
    let r=Record{value:42}
    let records:[]Record=[r,Record{value:7}]
    let old=removeAt(records,0)
    old.value=99
    println(r.value,pop(records).value)
    try:
        println(pop(a),pop(a),pop(a))
    catch err:
        println("empty")
    try:
        println(removeAt(f,-1))
    catch err:
        println("bounds")
"""
SORT = """import "lib/sort"
struct Row:
    key:int
    seq:int
fn less(a:Row,b:Row)->bool:
    return a.key<b.key
fn main():
    let nums=[5,3,1,5,2,0,-1]
    sort::ascending[int](nums)
    let words=["z","a","c","b","a"]
    sort::ascending[string](words)
    let floats=[1.5,-2.1,0.5]
    sort::ascending[float64](floats)
    println(nums,words,floats)
    let none:[]int=[]
    sort::ascending[int](none)
    let single=[2]
    sort::ascending[int](single)
    println(none,single)
    let rows:[]Row=[]
    for i in 0..129:
        push(rows,Row{key:(i*17)%9,seq:i})
    sort::ascendingBy[Row](rows,fnref[Row,Row,bool](less))
    for i in 1..len(rows):
        if rows[i-1].key>rows[i].key || (rows[i-1].key==rows[i].key && rows[i-1].seq>=rows[i].seq):
            throw "unstable comparator sort"
    println(len(rows),rows[0].key,rows[128].key)
    let rotation:[]Row=[]
    for i in 0..129:
        push(rotation,Row{key:(i*17)%9,seq:i})
    sort::ascendingByInPlace[Row](rotation,fnref[Row,Row,bool](less))
    for i in 0..len(rows):
        if rows[i].key!=rotation[i].key || rows[i].seq!=rotation[i].seq:
            throw "rotation sort differs"
    let descending:[]int=[]
    for i in 0..257:
        push(descending,256-i)
    sort::ascendingInPlace[int](descending)
    for i in 0..len(descending):
        if descending[i]!=i:
            throw "rotation numeric sort differs"
"""
EXPECTED='''true false 2 ["x", "z"] ["x", "y", "z"]
["x", "z", "y"] 4
0 9
2 3 [1]
[1, 6]
2.5 1.25 0
false true
99 7
empty
bounds
'''
SORT_EXPECTED='''[-1, 0, 1, 2, 3, 5, 5] ["a", "a", "b", "c", "z"] [-2.1, 0.5, 1.5]
[] [2]
129 0 8
'''
CONCURRENT = """import "native/concurrency"
fn writer(m:map[string]int)->int:
    for i in 0..200:
        let key="key"+intToString(i)
        m[key]=i
        let removed=mapDelete(m,key)
        if !removed:
            throw "lost key"
    return 7
fn removeWorker(items:[]int)->int:
    var total=0
    for i in 0..20:
        total+=removeAt(items,0)
    return total
fn main():
    let m:map[string]int={"permanent":1}
    let job=spawn(writer,m)
    for i in 0..200:
        let keys=mapKeys(m)
        if len(keys)<1 || keys[0]!="permanent":
            throw "invalid snapshot"
        for key in keys:
            if len(key)==0:
                throw "invalid snapshot key"
    println(join(job),len(m),mapKeys(m))
    let items:[]int=[]
    for i in 0..40:
        push(items,i)
    let other=spawn(removeWorker,items)
    var total=0
    for i in 0..20:
        total+=pop(items)
    println(total+join(other),len(items))
"""
NEGATIVE=[
    ('mapDelete(1,"x")','map'),
    ('mapDelete({"x":1},1)','map key type'),
    ('pop("x")','array'),
    ('removeAt([1],1.5)','index must be int'),
    ('pop([1],2)','argument'),
    ('removeAt([1])','argument'),
]
def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("compilers",nargs="+",type=Path);a=p.parse_args()
    with tempfile.TemporaryDirectory(prefix="tj-collections-") as d:
        d=Path(d);src=d/"collections.tj";src.write_text(SOURCE);sorting=d/"sort.tj";sorting.write_text(SORT);parallel=d/"parallel.tj";parallel.write_text(CONCURRENT);exe=d/"test";ir=d/"test.ll"
        for compiler in a.compilers:
            compiler=compiler.resolve()
            modes={"Go":{}} if "stage2" not in compiler.name else MODES
            for mode,flags in modes.items():
                env=dict(BASE,**flags)
                for path,expected in ((src,EXPECTED),(sorting,SORT_EXPECTED)):
                    for opt in ("-O0","-O3"):
                        result=require(run([compiler,"emit-ir",path,opt,"-o",ir],env))
                        # Generic imports deliberately use template preprocessing.
                        if path==src:
                            direct(result,src,mode)
                        assert "text_imports=0 legacy_escape=0" in result.stderr
                        require(run([compiler,"build",path,opt,"-o",exe],env))
                        for gc in ("full","generational"):
                            got=require(run([exe],dict(env,TJ_GC_MODE=gc,TJ_GC_STRESS_EVERY="1")))
                            assert got.stdout==expected,(compiler,mode,opt,gc,got.stdout)
                require(run([compiler,"emit-ir",parallel,"-O3","-o",ir],env))
                llvm=ir.read_text()
                for symbol in ("tj_map_delete","tj_pop","tj_remove_at"):
                    assert "call ptr @"+symbol+"(" in llvm,(compiler,mode,symbol)
                    assert not re.search(r"call void @tj_rt_lock\(\)\s+[^\n]*call ptr @"+symbol+r"\(",llvm),(compiler,mode,symbol)
                require(run([compiler,"build",parallel,"-O3","-o",exe],env))
                for gc in ("full","generational"):
                    for fibers in ("0","1"):
                        got=require(run([exe],dict(env,TJ_GC_MODE=gc,TJ_GC_STRESS_EVERY="1",TJ_ENABLE_FIBERS=fibers,TJ_POOL_INITIAL_WORKERS="4")))
                        assert got.stdout=='7 1 ["permanent"]\n780 0\n',(compiler,mode,gc,fibers,got.stdout)
                neg=d/"negative.tj"
                for expr,fragment in NEGATIVE:
                    neg.write_text("fn main():\n    println("+expr+")\n")
                    result=run([compiler,"check",neg],env)
                    assert result.returncode and fragment in result.stderr, result.stderr
                print(f"{compiler.name} {mode}: 12 execution profiles (including concurrent snapshots), {len(NEGATIVE)} collection diagnostics PASS",flush=True)
if __name__=="__main__":
    main()
