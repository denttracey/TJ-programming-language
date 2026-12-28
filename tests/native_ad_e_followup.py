#!/usr/bin/env python3
"""Cross-compiler semantic parity for new tuples, hygiene, map snapshots and typed trackers."""
import os, subprocess, sys, tempfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
os.chdir(ROOT)
ENV={k:v for k,v in os.environ.items() if k in ("TJ_CACHE_DIR", "TJ_BUILD_SCRIPTS_ROOT") or not k.startswith('TJ_')}
ENV['TJ_PATH']=str(ROOT)
CASES={
 'tuple_arity_test':'tuple arity: PASS',
 'generic_hygiene_test':'generic hygiene: PASS',
 'bt_typed_tracker_test':'typed tracker: PASS',
 'map_keys_test':'map keys: PASS',
}
NEG=[
 'fn main():\n    let a = mapKeys(1)\n',
 'fn main():\n    let a: []int = mapKeys({"x":1})\n',
 'fn main():\n    let a = mapKeys()\n',
 'fn main():\n    let a = mapKeys({"x":1},1)\n',
 'import "lib/bittorrent"\nfn main():\n    let r = btTrackerError("bad")\n    println(r.peersHxe)\n',
 'fn triple() -> (int,int,int):\n    return 1,2,3\nfn main():\n    let a,b = triple()\n',
 'fn pair() -> (int,int):\n    return 1,2\nfn main():\n    let a,b,c = pair()\n',
]
def run(cmd, env=ENV):
 return subprocess.run([str(x) for x in cmd],env=env,capture_output=True,timeout=240)
def ok(r,context):
 assert r.returncode==0,(context,r.returncode,r.stdout,r.stderr)
with tempfile.TemporaryDirectory(prefix='tj-ad-e-') as tmp:
 d=Path(tmp); src=d/'negative.tj'; binary=d/'program'
 for compiler in sys.argv[1:] or ['./tjc','./tjc-stage2-rebuilt']:
  for i,case in enumerate(NEG):
   src.write_text(case);r=run([compiler,'check',src]);diag=(r.stdout+r.stderr).lower();assert r.returncode==1 and diag.strip() and not any(x in diag for x in (b'panic:',b'fatal error:',b'segmentation fault',b'addresssanitizer')),(compiler,i,r.returncode,diag)
  count=0
  for case,expected in CASES.items():
   for profile in ['-O0','-O3','-Os']:
    ok(run([compiler,'build',f'examples/{case}.tj',profile,'-o',binary]),(compiler,case,profile))
    for gc in ['full','generational']:
     r=run([binary],dict(ENV,TJ_GC_MODE=gc,TJ_GC_STRESS_EVERY='1'));ok(r,(compiler,case,profile,gc));assert r.stdout==(expected+'\n').encode(),(compiler,case,profile,gc,r.stdout,r.stderr);count+=1
  print(f'{compiler}: {len(NEG)} clean rejections, {count} profile/GC executions PASS',flush=True)
