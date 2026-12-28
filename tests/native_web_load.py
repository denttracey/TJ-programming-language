#!/usr/bin/env python3
"""Equal-work concurrent loopback HTTP throughput, latency and sampled RSS.
Builds each compiler's demo; no external web service or load-testing package.
"""
import argparse, concurrent.futures, math, os, platform, statistics, subprocess, tempfile, threading, time
from pathlib import Path
from native_web import ENV, build
from native_web_extended import Server, request, response

def rss_kib(pid):
    try:
        if platform.system()=='Linux':
            for line in Path(f'/proc/{pid}/status').read_text().splitlines():
                if line.startswith('VmRSS:'):return int(line.split()[1])
        else:
            p=subprocess.run(['ps','-o','rss=','-p',str(pid)],capture_output=True,text=True,timeout=2)
            if p.returncode==0 and p.stdout.strip():return int(p.stdout.strip())
    except (OSError,ValueError,subprocess.SubprocessError):pass
    return 0

def benchmark(exe,clients,per_client,slots,fibers,waves=1):
    env=dict(ENV,TJ_ENABLE_FIBERS=fibers,TJ_POOL_INITIAL_WORKERS='4')
    # Exactly one keep-alive connection per client, same requests and bytes in all runs.
    with Server(exe,clients*waves,per_client,slots,10000,env=env) as server:
        stop=threading.Event();rss=[]
        def sample():
            while not stop.is_set():
                n=rss_kib(server.p.pid)
                if n:rss.append(n)
                stop.wait(.02)
        thread=threading.Thread(target=sample,daemon=True);thread.start()
        def worker(index):
            latencies=[]
            with server.connect() as s,s.makefile('rb') as f:
                for i in range(per_client):
                    t=time.perf_counter();s.sendall(request(b'/health'))
                    status,headers,body=response(f)
                    assert status==200 and body==b'{"status":"ok"}',(index,i,status,body)
                    assert headers[b'connection']==(b'close' if i+1==per_client else b'keep-alive')
                    latencies.append((time.perf_counter()-t)*1000)
            return latencies
        started=time.perf_counter()
        try:
            with concurrent.futures.ThreadPoolExecutor(max_workers=clients) as pool:
                lat=[]
                for wave in range(waves):
                    lat.extend(x for batch in pool.map(worker,range(clients)) for x in batch)
            elapsed=time.perf_counter()-started
            server.finish()
        finally:
            stop.set();thread.join(timeout=3)
        assert len(lat)==clients*per_client*waves
        lat.sort();p95=lat[math.ceil(.95*len(lat))-1]
        return len(lat),elapsed,len(lat)/elapsed,statistics.median(lat),p95,max(rss,default=0)/1024

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('compilers',nargs='*',default=['./tjc','./tjc-stage2-rebuilt']);p.add_argument('--clients',type=int,default=16);p.add_argument('--requests',type=int,default=25);p.add_argument('--slots',type=int,default=16);p.add_argument('--repetitions',type=int,default=3);p.add_argument('--waves',type=int,default=1);a=p.parse_args()
    if not 1<=a.clients<=128 or not 1<=a.requests<=100 or not 1<=a.slots<=128 or not 1<=a.repetitions<=10 or not 1<=a.waves<=100:raise SystemExit('invalid benchmark limits')
    print('Loopback, verified identical response bodies; latency ms, RSS sampled MiB. Not TLS or internet throughput.',flush=True)
    with tempfile.TemporaryDirectory(prefix='tj-web-bench-') as t:
        exe=Path(t)/'server'
        for cc in a.compilers:
            build(cc,'examples/tj-web-demo.tj',exe)
            for fibers in ('0','1'):
                for i in range(a.repetitions):
                    n,seconds,rps,p50,p95,rss=benchmark(exe,a.clients,a.requests,a.slots,fibers,a.waves)
                    print(f'{cc} fibers={fibers} repetition={i+1}: {n} requests in {seconds:.3f}s; {rps:.1f} req/s; p50={p50:.3f}ms p95={p95:.3f}ms; sampled RSS={rss:.2f} MiB',flush=True)
