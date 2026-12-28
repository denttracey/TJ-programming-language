#!/usr/bin/env python3
"""Run repeated, isolated compiler comparisons over increasing source sizes.

Each size has its own warm-up and alternating trials; each generated binary is
checked against an independent checksum under both collectors. Run on an idle
machine. Use --heap-min-bytes to control both revisions' full-heap budgets.
The optional allocation profiling runs are separate from timing trials.
"""
import argparse, pathlib, subprocess, sys
p=argparse.ArgumentParser(description=__doc__)
p.add_argument('old');p.add_argument('new');p.add_argument('--groups',type=int,nargs='+',default=[10,40,80]);p.add_argument('--trials',type=int,default=3)
p.add_argument('--collector',choices=('full','generational'),default='full');p.add_argument('--nursery-bytes',type=int,default=33554432)
p.add_argument('--heap-min-bytes',type=int);p.add_argument('--profile-memory',action='store_true');p.add_argument('--ablate-storage',action='store_true');p.add_argument('--compiler-source');p.add_argument('--timeout',type=int,default=600)
a=p.parse_args();script=pathlib.Path(__file__).resolve().with_name('native_phase6_compiler_bench.py')
for group in a.groups:
    assert group>=1
    print(f'=== scalability: {6*group+1} functions ===',flush=True)
    args=[sys.executable,str(script),a.old,a.new,'--groups',str(group),'--trials',str(a.trials),'--collector',a.collector,'--nursery-bytes',str(a.nursery_bytes),'--timeout',str(a.timeout)]
    if a.heap_min_bytes is not None:args+=['--heap-min-bytes',str(a.heap_min_bytes)]
    if a.profile_memory:args+=['--profile-memory']
    if a.ablate_storage:args+=['--ablate-storage']
    subprocess.run(args,check=True)
if a.compiler_source:
    print('=== scalability: full compiler source ===',flush=True)
    subprocess.run([*args,'--compiler-source',a.compiler_source],check=True)
print('Compiler memory and scalability matrix: PASS',flush=True)
