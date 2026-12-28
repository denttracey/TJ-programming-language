#!/usr/bin/env python3
"""Byte identity, transactional publication, and allocation boundaries for Stage 2."""
import argparse, hashlib, json, os, re, subprocess, tempfile
from pathlib import Path
from native_strict_cfg_regression import STRICT, ROOT

PHASES={'load/parse','check','IR instructions','IR index/effects','IR rendering'}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('compiler', type=Path)
    p.add_argument('--report-json', type=Path, required=True)
    p.add_argument('--sources', nargs='+', default=['examples/hello.tj','examples/phase_i_http_test.tj','examples/tj-torrent.tj','selfhost/compiler_driver.tj'])
    p.add_argument('--gc', nargs='+', default=['full','generational'], choices=['full','generational'])
    a=p.parse_args(); compiler=a.compiler.resolve(strict=True)
    rows=[]
    def run(src,dst,gc,stream,workers='1',profile=True):
        env=dict(STRICT,TJ_COMPILER_STREAM_IR=str(stream),TJ_COMPILER_WORKERS=workers,TJ_GC_MODE=gc,TJ_REQUIRE_GC='1',TJ_COMPILER_PHASE_TRACE='1',TJ_COMPILER_ALLOC_TRACE='1' if profile else '0',TJ_COMPILER_MEMORY_BUDGET_MB='2048')
        return subprocess.run([str(compiler),'emit-ir',str(src),'-O3','-o',str(dst)],cwd=ROOT,env=env,capture_output=True,text=True,timeout=300)
    with tempfile.TemporaryDirectory(prefix='tj-stream-') as directory:
        d=Path(directory); reference=d/'buffered output.ll'; out=d/'streamed output.ll'
        for source in a.sources:
            for gc in a.gc:
                record={'source':source,'gc':gc,'pass':False}; rows.append(record)
                try:
                    ref=run(source,reference,gc,0); stream=run(source,out,gc,1)
                    phases={name:{'requests':int(n),'payload_bytes':int(b),'live_payload_bytes':int(l)} for name,n,b,l in re.findall(r'^TJ compiler allocations: phase=(.*?) requests=(\d+) payload_bytes=(\d+) live_payload_bytes=(\d+)$',stream.stderr,re.M)}
                    record.update(reference_exit=ref.returncode,stream_exit=stream.returncode,allocation_phases=phases,reference_log=ref.stderr,stream_log=stream.stderr)
                    if ref.returncode==stream.returncode==0 and reference.is_file() and out.is_file():
                        record['sha256']=hashlib.sha256(out.read_bytes()).hexdigest()
                        record['pass']=reference.read_bytes()==out.read_bytes() and set(phases)==PHASES and all(x['requests']>0 and x['payload_bytes']>0 for x in phases.values()) and not list(d.glob('*.tmp.*'))
                except subprocess.TimeoutExpired:
                    record['error']='timeout'
                print(source,gc,'PASS' if record['pass'] else 'FAIL',flush=True)
        # Fail before publication and on rename failure. Existing destination must survive.
        out.write_bytes(b'prior output\n'); bad=d/'bad.tj'; bad.write_text('fn main(:\n')
        invalid=run(bad,out,'full',1,profile=False)
        preserve=invalid.returncode!=0 and out.read_bytes()==b'prior output\n'
        blocked=d/'directory.ll'; blocked.mkdir(); (blocked/'sentinel').write_text('unchanged')
        rename=run(ROOT/'examples/hello.tj',blocked,'full',1,profile=False)
        rename_safe=rename.returncode!=0 and (blocked/'sentinel').read_text()=='unchanged' and not list(d.glob('*.tmp.*'))
        absent=run(ROOT/'examples/hello.tj',d/'missing'/'out.ll','full',1,profile=False)
        missing_safe=absent.returncode!=0 and not (d/'missing').exists()
        quiet=run(ROOT/'examples/hello.tj',out,'full',1,profile=False)
        quiet_ok=quiet.returncode==0 and 'TJ compiler allocations:' not in quiet.stderr
        failure={'invalid_preserves_output':preserve,'rename_failure_preserves_destination':rename_safe,'missing_directory_fails':missing_safe,'profile_opt_in':quiet_ok}
        print('transactional and profiling checks',failure,flush=True)
    report={'schema':1,'rows':rows,'failure_checks':failure,'pass':all(r['pass'] for r in rows) and all(failure.values())}
    a.report_json.write_text(json.dumps(report,indent=2)+'\n')
    return 0 if report['pass'] else 1

if __name__=='__main__': raise SystemExit(main())
