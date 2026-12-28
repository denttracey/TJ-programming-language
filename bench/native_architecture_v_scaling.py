#!/usr/bin/env python3
"""Alternating old/new equivalent-work compiler scalability matrix."""
import argparse,json,pathlib,statistics,subprocess,sys,tempfile
P=argparse.ArgumentParser(description=__doc__)
P.add_argument('old');P.add_argument('new');P.add_argument('--groups',default='40,120,240');P.add_argument('--trials',type=int,default=3);P.add_argument('--report-json',type=pathlib.Path,required=True)
P.add_argument('--extended-typed',action='store_true',help='Enable expanded lowering for both revisions; equivalent work, not byte-identical IR')
P.add_argument('--ablate-extended-typed',action='store_true',help='Compare default against expanded lowering; equivalent work, not byte-identical IR')
a=P.parse_args(); groups=[int(x) for x in a.groups.split(',')];assert groups and all(x>0 for x in groups)
root=pathlib.Path(__file__).resolve().parents[1]; results=[]
with tempfile.TemporaryDirectory(prefix='tj-v-scale-') as td:
    for n in groups:
        out=pathlib.Path(td)/f'{n}.json'
        mode=['--ablate-extended-typed'] if a.ablate_extended_typed else (['--extended-typed'] if a.extended_typed else ['--require-identical-ir'])
        subprocess.run([sys.executable,str(root/'bench/native_phase6_compiler_bench.py'),str(pathlib.Path(a.old).resolve()),str(pathlib.Path(a.new).resolve()),'--groups',str(n),'--trials',str(a.trials),'--pointer-corpus','--collector','generational','--nursery-bytes','33554432','--workers','1','--profile-memory','--report-json',str(out)]+mode,cwd=root,check=True)
        results.append(json.loads(out.read_text()))
        a.report_json.write_text(json.dumps({'schema':1,'groups':groups,'completed':len(results),'reports':results},indent=2)+'\n')
        print(f'Scalability groups={n}: PASS',flush=True)
print('Architecture V scalability: PASS')
