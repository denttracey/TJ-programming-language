#!/usr/bin/env python3
"""Measure identical compiler input at different worker counts, alternating order."""
import argparse,hashlib,os,re,statistics,subprocess,tempfile,time,platform
from pathlib import Path
p=argparse.ArgumentParser(description=__doc__);p.add_argument('compiler');p.add_argument('--workers',nargs='+',default=['1','2','4','auto']);p.add_argument('--budget-mb',type=int,default=768);p.add_argument('--trials',type=int,default=3);p.add_argument('--groups',type=int,default=40);p.add_argument('--compiler-source');p.add_argument('--collector',choices=['full','generational'],default='generational');p.add_argument('--nursery-bytes',type=int,default=33554432);p.add_argument('--timeout',type=int,default=900);p.add_argument('--adaptive-gc',action='store_true');p.add_argument('--fixed-workers',action='store_true');p.add_argument('--heap-batch',type=int,default=128);p.add_argument('--pause-trace',action='store_true');a=p.parse_args()
assert a.trials>=1 and a.groups>=2 and a.budget_mb>=128 and 1<=a.heap_batch<=256
compiler=Path(a.compiler).resolve(strict=True);os.chdir(Path(__file__).resolve().parents[1]);base={k:v for k,v in os.environ.items() if k in ("TJ_CACHE_DIR", "TJ_BUILD_SCRIPTS_ROOT") or not k.startswith('TJ_')};base['TJ_COMPILER_INTERNALS']='1'
with tempfile.TemporaryDirectory(prefix='tj-parallel-bench-') as td:
 d=Path(td);probe=d/'corpus.tj';out=d/'corpus.ll';lines=[]
 for i in range(a.groups):
  lines += [f'fn leaf{i}(x: int) -> int:',f'    return x * 3 + {i}',f'fn branch{i}(x: int) -> int:',f'    if x < 5:',f'        return leaf{i}(x)',f'    return leaf{i}(x + 1)',f'fn text{i}() -> int:',f'    let s = "literal {i}"','    return len(s)',f'fn loop{i}(x: int) -> int:',f'    var n = x','    var j = 0','    while j < 8:',f'        n += leaf{i}(j)','        j += 1','    return n']
 lines += ['fn main():','    var sum = 0',*[f'    sum += branch{i}({i%9}) + text{i}() + loop{i}({i})' for i in range(a.groups)],'    println(sum)'];probe.write_text('\n'.join(lines)+'\n')
 expected=sum(3*(i%9+(i%9>=5))+i+len(f'literal {i}')+i+84+8*i for i in range(a.groups))
 src=Path(a.compiler_source).resolve(strict=True) if a.compiler_source else probe
 rows={n:[] for n in a.workers};digest=None
 print(f'Input SHA256={hashlib.sha256(src.read_bytes()).hexdigest()} budget_mb={a.budget_mb} collector={a.collector} nursery={a.nursery_bytes} adaptive_gc={int(a.adaptive_gc)} dynamic_workers={int(not a.fixed_workers)} heap_batch={a.heap_batch}',flush=True)
 def emit(n):
  global digest
  env=dict(base,TJ_COMPILER_WORKERS=n,TJ_COMPILER_MEMORY_BUDGET_MB=str(a.budget_mb),TJ_COMPILER_WORKER_TRACE='1',TJ_COMPILER_PHASE_TRACE='1',TJ_GC_MODE=a.collector,TJ_GC_NURSERY_BYTES=str(a.nursery_bytes),TJ_COMPILER_ADAPTIVE_GC=str(int(a.adaptive_gc)),TJ_COMPILER_DYNAMIC_WORKERS=str(int(not a.fixed_workers)),TJ_COMPILER_HEAP_BATCH=str(a.heap_batch),TJ_GC_PAUSE_TRACE=str(int(a.pause_trace)))
  t=platform.system();wrapper=['/usr/bin/time','-v' if t=='Linux' else '-l'] if t in ('Linux','Darwin') else []
  start=time.perf_counter();r=subprocess.run([*wrapper,str(compiler),'emit-ir',str(src),'-O3','-o',str(out)],env=env,capture_output=True,text=True,timeout=a.timeout,check=True);elapsed=(time.perf_counter()-start)*1000
  h=hashlib.sha256(out.read_bytes()).hexdigest();assert digest in (None,h),'worker-dependent output';digest=h
  m=re.search(r'Maximum resident set size \(kbytes\):\s*(\d+)',r.stderr) if t=='Linux' else re.search(r'(\d+)\s+maximum resident set size',r.stderr) if t=='Darwin' else None
  rss=int(m[1])/(1024 if t=='Darwin' else 1) if m else None
  effective=re.findall(r'(?:render|root) workers=(\d+)',r.stderr)
  wave=re.findall(r'wave workers=(\d+)',r.stderr)
  initial=effective[-1] if effective else 'unknown'
  final=wave[-1] if wave else initial
  major=[int(x)/1e6 for x in re.findall(r'GC pause: kind=major ns=(\d+)',r.stderr)]
  return elapsed,rss,initial,final,major
 for n in a.workers:emit(n)
 for trial in range(a.trials):
  for n in (a.workers if trial%2==0 else list(reversed(a.workers))):
   row=emit(n);rows[n].append(row);print(f'trial={trial+1} requested={n} effective={row[2]} final={row[3]} emit_ms={row[0]:.3f} rss_kib={row[1]} major_count={len(row[4])} major_max_ms={max(row[4],default=0):.3f}',flush=True)
 exe=d/'program';subprocess.run(['sh','dist/scripts/link-native.sh','runtime/tj_runtime.c',out,exe,'-O3'],env=base,check=True,capture_output=True,timeout=180)
 if a.compiler_source:
  subprocess.run([exe,'emit-ir',probe,'-O3','-o',out],env=base,check=True,capture_output=True,timeout=a.timeout);target=d/'probe';subprocess.run(['sh','dist/scripts/link-native.sh','runtime/tj_runtime.c',out,target,'-O3'],env=base,check=True,capture_output=True,timeout=180);exe=target
 assert subprocess.check_output([exe],env=dict(base,TJ_GC_MODE=a.collector,TJ_GC_STRESS_EVERY='5'),text=True,timeout=180).strip()==str(expected)
 for n,rs in rows.items():
  rss=[r[1] for r in rs if r[1] is not None];print(f'workers={n} median_emit_ms={statistics.median(r[0] for r in rs):.3f} median_rss_kib={statistics.median(rss) if rss else "unavailable"} effective={rs[-1][2]} final={rs[-1][3]} major_max_median_ms={statistics.median(max(r[4],default=0) for r in rs):.3f}')
 print(f'Parallel compiler equivalent-work benchmark: PASS checksum={expected} ir_sha256={digest}')
