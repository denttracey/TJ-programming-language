#!/usr/bin/env python3
"""Compare identical idiomatic TJ source on two compiler checkpoints (shared-host evidence)."""
import argparse
import json
import os
from pathlib import Path
import re
import statistics
import subprocess
import tempfile
import time

PROGRAMS = {
    "slice_append": '''fn main():
    let src=bytesFromHex("00112233ff")
    let dst=bytearray(16)
    for i in 0..100000:
        dst.extend(bytesSlice(src,1,3))
        dst.consume(3)
    println(dst.length())
''',
    "string_concat3": '''fn main():
    let a=arg(0)
    let b=" "
    let c=arg(1)
    var total=0
    for i in 0..100000:
        let s=a+b+c
        total+=len(s)
    println(total)
''',
    "bytes_concat3": '''fn main():
    let a=bytesFromHex(arg(0))
    let b=bytesFromHex("20")
    let c=bytesFromHex(arg(1))
    var total=0
    for i in 0..100000:
        let s=a.concat(b).concat(c)
        total+=len(s)
    println(total)
''',
    "slice_decode": '''fn main():
    let src=bytesFromHex(arg(0))
    var total=0
    for i in 0..100000:
        let s=bytesSlice(src,1,3).decode()
        total+=len(s)
    println(total)
''',
}
def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("baseline",type=Path)
    p.add_argument("baseline_tree",type=Path)
    p.add_argument("current",type=Path)
    p.add_argument("--trials",type=int,default=7)
    p.add_argument("--json",type=Path,required=True)
    a=p.parse_args()
    root=Path(__file__).resolve().parents[1]
    base={k:v for k,v in os.environ.items() if not k.startswith("TJ_") or k in ("TJ_CACHE_DIR","TJ_BUILD_SCRIPTS_ROOT")}
    base.update(TJ_COMPILER_BACKEND="strict",TJ_COMPILER_WORKERS="1")
    results={}
    with tempfile.TemporaryDirectory(prefix="tj-automatic-bench-") as tmp:
        for name,program in PROGRAMS.items():
            d=Path(tmp); src=d/"work.tj"; src.write_text(program)
            results[name]={}
            expected=None
            for label,c,tree in (("baseline",a.baseline,a.baseline_tree),("current",a.current,root)):
                env=dict(base,TJ_PATH=str(tree.resolve()))
                exe=d/label
                subprocess.run([str(c.resolve()),"build",str(src),"-O3","-o",str(exe)],cwd=tree,env=env,check=True,capture_output=True,timeout=300)
                argv=[str(exe),"4142434445","464748"]
                run=lambda e: subprocess.run(argv,cwd=tree,env=e,capture_output=True,text=True,check=True,timeout=120)
                prof=run(dict(env,TJ_RUNTIME_PROFILE="1"))
                if expected is None:
                    expected=prof.stdout
                assert prof.stdout==expected,(name,label,prof.stdout,expected)
                count=re.search(r"TJ GC allocations: requests=(\d+) requested_payload_bytes=(\d+)",prof.stderr)
                assert count,prof.stderr
                times=[]
                for _ in range(a.trials):
                    t=time.perf_counter()
                    result=run(env)
                    times.append((time.perf_counter()-t)*1000)
                    assert result.stdout==expected
                results[name][label]={"allocations":int(count[1]),"payload_bytes":int(count[2]),"median_ms":statistics.median(times),"trials_ms":times,"output":expected.strip()}
            print(name,results[name],flush=True)
    a.json.write_text(json.dumps({"host":"shared; not isolated release evidence","optimization":"-O3","trials":a.trials,"results":results},indent=2)+"\n")
if __name__=="__main__":
    main()
