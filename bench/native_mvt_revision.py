#!/usr/bin/env python3
"""Paired MVT render workload; verify identical bytes, then profile separately."""
import argparse, hashlib, json, os, platform, re, statistics, subprocess, tempfile, time
from pathlib import Path

SOURCE = '''import "lib/web_mvt"
import "lib/json"
fn main():
    let templates=webmvt::templates()
    webmvt::add(templates,"list","{{#each rows}}<p>{{name}}/{{name}}:{{n}}/{{active}}/{{root.title}}</p>{{/each}}")
    let b=bytearray()
    b.extend("{\\"title\\":\\"<&>\\",\\"rows\\":[".encode())
    for i in 0..64:
        if i>0:
            b.extend(",".encode())
        b.extend(("{\\"name\\":\\"item & <x>\\",\\"n\\":"+toString(i)+",\\"active\\":true,\\"unused\\":{\\"u\\":[1,2,3,4,5],\\"v\\":\\"ignored\\"}}").encode())
    b.extend("]}".encode())
    let model=json::parse(b.freeze())
    let page=webmvt::Page{status:200,template:"list",layout:"",model:model}
    var total=0
    for i in 0..parseInt(arg(0)):
        let response=webmvt::render(templates,page)
        total+=len(response.body)
        if i==0:
            println(response.body.hex())
    println(total)
'''
def sha(p): return hashlib.sha256(p.read_bytes()).hexdigest()
def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("baseline", type=Path)
    p.add_argument("updated", type=Path)
    p.add_argument("--trials",type=int,default=7)
    p.add_argument("--renders",type=int,default=50)
    p.add_argument("--json",type=Path,required=True)
    a=p.parse_args()
    if a.trials<1 or a.renders<1:p.error("positive counts required")
    compilers=[a.baseline.resolve(strict=True),a.updated.resolve(strict=True)]
    result={"schema":1,"platform":platform.platform(),"isolation":"not established (shared-host development data)","profile":"-O3","renders":a.renders,"rows":[]}
    with tempfile.TemporaryDirectory(prefix="tj-mvt-bench-") as tmp:
        d=Path(tmp); src=d/"mvt.tj";src.write_text(SOURCE)
        rows=[]; exes=[]; envs=[]
        for compiler in compilers:
            root=compiler.parent
            env={k:v for k,v in os.environ.items() if not k.startswith("TJ_")}
            env.update(TJ_PATH=str(root),TJ_RUNTIME=str(root/"runtime/tj_runtime.c"),TJ_BUILD_SCRIPTS_ROOT=str(root),TJ_GC_MODE="generational",TJ_GC_NURSERY_BYTES="33554432",TJ_GC_WORKERS="1",TJ_COMPILER_WORKERS="1")
            exe=d/f"mvt-{len(exes)}"
            subprocess.run([compiler,"build",src,"-O3","-o",exe],cwd=root,env=env,check=True,timeout=300)
            exes.append(exe);envs.append(env)
            rows.append({"compiler":str(compiler),"compiler_sha256":sha(compiler),"mvt_sha256":sha(root/"lib/web_mvt.tj"),"wall_ms":[]})
        expected_body="".join(f"<p>item &amp; &lt;x&gt;/item &amp; &lt;x&gt;:{i}/true/&lt;&amp;&gt;</p>" for i in range(64)).encode()
        expected=expected_body.hex()+"\n"+str(len(expected_body)*a.renders)+"\n"
        def execute(i,prof=False):
            env=dict(envs[i])
            if prof:env["TJ_RUNTIME_PROFILE"]="1"
            start=time.perf_counter()
            r=subprocess.run([exes[i],str(a.renders)],env=env,capture_output=True,text=True,check=True,timeout=180)
            elapsed=(time.perf_counter()-start)*1000
            assert r.stdout==expected,(i,r.stdout[:120],r.stderr)
            return elapsed,r.stderr
        for i in range(2):execute(i)
        for trial in range(a.trials):
            for i in ((0,1) if trial%2==0 else (1,0)):
                elapsed,_=execute(i);rows[i]["wall_ms"].append(elapsed)
        for i in range(2):
            _,log=execute(i,True)
            requests=re.search(r"TJ GC allocations: requests=(\d+) requested_payload_bytes=(\d+)",log)
            assert requests,log
            rows[i].update(median_ms=statistics.median(rows[i]["wall_ms"]),allocation_requests=int(requests[1]),requested_payload_bytes=int(requests[2]),profile_log=log)
        result.update(rows=rows,body_sha256=hashlib.sha256(expected_body).hexdigest(),body_bytes=len(expected_body),passed=True)
        a.json.write_text(json.dumps(result,indent=2)+"\n")
        for row in rows:print({k:v for k,v in row.items() if k!="profile_log"},flush=True)
if __name__=="__main__":main()
