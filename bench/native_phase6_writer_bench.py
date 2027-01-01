#!/usr/bin/env python3
"""Equivalent-work text-gate and scalar map lookup microbenchmark.
Counts are collected separately from elapsed-time runs. No external services.
"""
import argparse, os, re, statistics, subprocess, tempfile, time
from pathlib import Path
p=argparse.ArgumentParser(description=__doc__)
p.add_argument('compiler',type=Path);p.add_argument('--trials',type=int,default=3);p.add_argument('--iterations',type=int,default=3000)
a=p.parse_args();assert a.trials>0 and a.iterations>0
compiler=a.compiler.resolve(strict=True)
os.chdir(Path(__file__).resolve().parents[1]);base={k:v for k,v in os.environ.items() if k in ("TJ_CACHE_DIR", "TJ_BUILD_SCRIPTS_ROOT") or not k.startswith('TJ_')}
def run(cmd,env=base):
    r=subprocess.run([str(x) for x in cmd],env=env,capture_output=True,text=True,timeout=300)
    if r.returncode: raise RuntimeError(f'{cmd}: {r.returncode}\n{r.stdout}\n{r.stderr}')
    return r
with tempfile.TemporaryDirectory(prefix='tj-writer-bench-') as td:
    d=Path(td);src=d/'bench.tj';ll=d/'bench.ll'; exes={}
    template='''import "native/concurrency"
fn worker(n: int) -> int:
    let m: map[string]any = {"n": 42, "label": "number"}
    let raw: string = "  Alpha Beta  "
    var count: int = 0
    var i: int = 0
    while i < n:
        let cleaned = raw.strip().lower()
        let tokens = split(cleaned, " ")
        let formatted = toString(i)
        count += len(tokens[0]) + len(tokens[1]) + len(formatted) + LOOKUP
        i += 1
    return count
fn main():
    let a = spawn(worker, N)
    let b = spawn(worker, N)
    let c = spawn(worker, N)
    let d = spawn(worker, N)
    println(join(a) + join(b) + join(c) + join(d))
'''
    variants={'reference':('toInt(toString(m["n"]))','0'),'text-gate':('toInt(toString(m["n"]))','1'),'map-int':('mapInt(m, "n")','0'),'combined':('mapInt(m, "n")','1')}
    runtime=dict(base,TJ_GC_MODE='generational',TJ_GC_NURSERY_BYTES='262144',TJ_POOL_INITIAL_WORKERS='4')
    for name,(expr,flag) in variants.items():
        src.write_text(template.replace('LOOKUP',expr).replace(' N)',' '+str(a.iterations)+')'))
        run([compiler,'emit-ir',src,'-O3','-o',ll],dict(base,TJ_COMPILER_FAST_WRITER=flag))
        if flag=='1': assert 'call ptr @tj_parallel_str_strip(' in ll.read_text()
        if name in ('map-int','combined'): assert 'call i64 @tj_map_int_i64(' in ll.read_text()
        exes[name]=d/name;run(['sh','dist/scripts/link-native.sh','runtime/tj_runtime.c',ll,exes[name],'-O3'])
    expected=str(4*sum(51+len(str(i)) for i in range(a.iterations)))
    rows={name:[] for name in variants}
    for i in range(a.trials+1):
        for name in (list(variants) if i%2==0 else list(reversed(variants))):
            start=time.perf_counter_ns();r=run([exes[name]],runtime);ms=(time.perf_counter_ns()-start)/1e6
            assert r.stdout.strip()==expected,(name,r.stdout,expected)
            if i: rows[name].append(ms)
    for name in variants:
        r=run([exes[name]],dict(runtime,TJ_RUNTIME_PROFILE='1'));assert r.stdout.strip()==expected
        match=re.search(r'^TJ profile runtime_writer_wait calls=(\d+) total_ns=(\d+) contended=(\d+)$',r.stderr,re.M)
        assert match,r.stderr
        print(f'{name}: median_ms={statistics.median(rows[name]):.3f} writer_calls={match[1]} writer_ns={match[2]} contended={match[3]}',flush=True)
    print(f'Equivalent-work writer and map benchmark: PASS checksum={expected}',flush=True)
