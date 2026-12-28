#!/usr/bin/env python3
"""Compare root scanning with identical graphs and collection counts; no speedup assertion."""
import os,statistics,subprocess,tempfile,sys
from pathlib import Path
os.chdir(Path(__file__).resolve().parents[1]);base={k:v for k,v in os.environ.items() if k in ("TJ_CACHE_DIR", "TJ_BUILD_SCRIPTS_ROOT") or not k.startswith('TJ_')}
trials=int(os.getenv('TJ_ROOT_BENCH_TRIALS','5'));assert trials>=1
values=list(range(4096));expected=0
for r in range(60):
 for i in range(128): values[(r*128+i)%4096]=r*128+i
 expected+=sum(values)
with tempfile.TemporaryDirectory() as td:
 exe=Path(td)/'root-batch';subprocess.run([os.getenv('CC','clang'),'-O2','-pthread','bench/native_gc_root_batch.c',*(['-ldl','-lm'] if sys.platform.startswith('linux') else []),'-o',exe],check=True,timeout=180)
 for gc in ('full','generational'):
  rows={b:[] for b in ('0','1')}
  def run(b):
   r=subprocess.run([exe],env=dict(base,TJ_GC_MODE=gc,TJ_GC_BATCH_ROOTS=b,TJ_GC_WORKERS='1',TJ_RUNTIME_PROFILE='1'),capture_output=True,text=True,check=True,timeout=180)
   d={k:int(v) for k,v in (x.split('=') for x in r.stdout.split())};assert d['checksum']==expected and d['collections']==60 and d['requests']==11776 and d['header']==64,d;return d
  for b in rows:run(b)
  for t in range(trials):
   for b in (rows if t%2==0 else reversed(rows)):rows[b].append(run(b))
  for b,rs in rows.items():print(f'collector={gc} batch_roots={b} trials={trials} checksum={expected} collections=60 requests=11776 '+ ' '.join(f'{k[:-3]}_ms={statistics.median(d[k] for d in rs)/1e6:.3f}' for k in ('root_ns','total_ns','p95_ns','max_ns')),flush=True)
 print('Wide root scanning equivalent-work benchmark: PASS')
