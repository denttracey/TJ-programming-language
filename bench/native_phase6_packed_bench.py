#!/usr/bin/env python3
"""Isolated, alternating old/new compilation benchmark with equivalent source input.
Only unused declarations for the new private helper ABI may be ignored in IR comparisons.
--full uses the OLD generated compiler driver as the common input for both compilers.
"""
import argparse, difflib, hashlib, json, os, platform, re, shutil, statistics, subprocess, tempfile, time
from pathlib import Path
p=argparse.ArgumentParser(description=__doc__)
p.add_argument('old_compiler',type=Path);p.add_argument('new_compiler',type=Path)
p.add_argument('--old-source',type=Path,required=True);p.add_argument('--trials',type=int,default=3)
p.add_argument('--workers',nargs='+',default=['1','auto']);p.add_argument('--budget-mb',type=int,default=1024)
p.add_argument('--ir-arenas',action='store_true',help='Enable per-function scratch arenas only for the new compiler');p.add_argument('--groups',type=int,default=80);p.add_argument('--full',action='store_true');p.add_argument('--arenas',action='store_true')
p.add_argument('--artifacts',type=Path,help='Keep emitted IR, timing logs and diff in this directory')
p.add_argument('--balanced-ir',action='store_true',help='Enable cost-balanced IR lanes only for the new compiler')
p.add_argument('--profile-locks',action='store_true',help='Instrument runtime lock acquisitions; not a throughput benchmark')
p.add_argument('--allow-ir-differences',action='store_true',help='Explicitly permit cross-revision IR changes after execution checks; within-revision determinism is always required')
a=p.parse_args();assert a.trials>0 and a.groups>=8
artifact_dir=a.artifacts.resolve() if a.artifacts else None
if artifact_dir: artifact_dir.mkdir(parents=True,exist_ok=True)
new=Path(__file__).resolve().parents[1];old=a.old_source.resolve(strict=True)
roots={'old':old,'new':new};comps={'old':a.old_compiler.resolve(strict=True),'new':a.new_compiler.resolve(strict=True)}
base={k:v for k,v in os.environ.items() if k in ("TJ_CACHE_DIR", "TJ_BUILD_SCRIPTS_ROOT") or not k.startswith('TJ_')};base['TJ_COMPILER_INTERNALS']='1';system=platform.system();assert system in ('Linux','Darwin')
extra=re.compile(rb'^declare (?:ptr|i64) @tj_(?:map_int(?:_i64)?|compiler_(?:packed_(?:get|len|push|set|seal|get_i64|len_i64)|seal_graph|arena_phase|array_truncate|array_extend))\([^\n]*\)\n',re.M)
def run(cmd,env=base,cwd=new):
    r=subprocess.run([str(x) for x in cmd],env=env,cwd=cwd,capture_output=True,text=True,timeout=1200)
    if r.returncode: raise RuntimeError(f'{cmd}: {r.returncode}\n{r.stdout}\n{r.stderr}')
    return r
def normalized(raw):
    # Only declarations unused by the module may be ignored.
    def unused(match):
        name=match.group().split(b'@',1)[1].split(b'(',1)[0]
        return b'' if raw.count(b'@'+name+b'(')==1 else match.group()
    return extra.sub(unused,raw)
def phase_diagnostics(stderr, elapsed_ms):
    pairs=re.findall(r'^TJ compiler phase: (.*?) ms=(\d+)$',stderr,re.M)
    phases={k:int(v) for k,v in pairs}
    errors=[]
    if len(pairs)!=len(phases): errors.append('duplicate phase records')
    # These four phases are non-overlapping; allow a tiny rounding tolerance.
    expected={'load/parse','check','IR instructions','escape summaries'}
    if not expected.issubset(phases): errors.append('missing phase records: '+str(sorted(expected-phases.keys())))
    if any(v>elapsed_ms+5 for v in phases.values()) or sum(phases.get(k,0) for k in expected)>elapsed_ms+5:
        errors.append(f'impossible phase duration for wall time {elapsed_ms:.3f}ms')
    return phases, errors
def save_artifacts(d,reason):
    global artifact_dir
    if artifact_dir is None: artifact_dir=Path(tempfile.mkdtemp(prefix='tj-ir-bench-diagnostics-',dir=Path.cwd()))
    for x in d.iterdir():
        if x.suffix in ('.ll','.log','.json','.diff'): shutil.copy2(x,artifact_dir/x.name)
    print(f'{reason}: diagnostics retained at {artifact_dir}',flush=True)
def write_diff(d):
    old=normalized((d/'old.ll').read_bytes()).decode('utf-8').splitlines(keepends=True)
    new=normalized((d/'new.ll').read_bytes()).decode('utf-8').splitlines(keepends=True)
    # Diffing a multi-megabyte monolithic module can be quadratic. Split into
    # named functions and compare changed functions individually.
    def chunks(lines):
        parts={}; name='module-preamble'; current=[]
        for line in lines:
            m=re.match(r'^define .*?@([^ (]+)\(',line)
            if m: parts[name]=current; name=m[1];current=[]
            current.append(line)
        parts[name]=current;return parts
    x,y=chunks(old),chunks(new)
    changed=[k for k in sorted(x.keys()|y.keys()) if x.get(k)!=y.get(k)]
    with (d/'normalized-ir.diff').open('w') as f:
        f.write(f'Changed sections: {len(changed)}\n')
        for k in changed:
            f.write(''.join(difflib.unified_diff(x.get(k,[]),y.get(k,[]),fromfile='old:'+k,tofile='new:'+k,n=2)))
    print('Changed IR sections:',len(changed),changed[:20],flush=True)
with tempfile.TemporaryDirectory(prefix='tj-packed-bench-') as td:
    d=Path(td);src=d/'corpus.tj';lines=[]
    if a.full: src=old/'selfhost/compiler_driver.tj'; assert src.exists(),'run sh selfhost/build.sh in old tree first'
    else:
        for i in range(a.groups):
            lines += [f'fn leaf{i}(x: int) -> int:','    if x < 5:',f'        return x + {i}',f'    return x * 2 + {i}',f'fn caller{i}() -> int:',f'    return leaf{i}(3)',f'fn managed{i}(values: []int) -> int:',f'    return len(values) + {i}']
        lines+=['fn main():','    let values: []int = [1, 2, 3]','    var total = 0',*[f'    total += caller{i}() + managed{i}(values)' for i in range(a.groups)],'    println(total)'];src.write_text('\n'.join(lines)+'\n')
    print(f'Input SHA256={hashlib.sha256(src.read_bytes()).hexdigest()} full={a.full} arenas={a.arenas} new_ir_arenas={a.ir_arenas}',flush=True)
    hashes={}
    invalid_timings=[]
    serial=0
    def emit(rev,workers):
        global serial
        serial += 1
        env=dict(base,TJ_COMPILER_WORKERS=workers,TJ_COMPILER_MEMORY_BUDGET_MB=str(a.budget_mb),TJ_GC_MODE='generational',TJ_GC_NURSERY_BYTES='33554432',TJ_COMPILER_COMPACT_AST='1',TJ_COMPILER_EARLY_PLAN='1',TJ_COMPILER_PARALLEL_CLONES='1',TJ_COMPILER_PARALLEL_SWEEP='auto',TJ_COMPILER_ARENAS=str(int(a.arenas)),TJ_COMPILER_IR_ARENAS=str(int(a.ir_arenas and rev=='new')),TJ_COMPILER_EPOCH_COLLECT=str(int(a.arenas)),TJ_COMPILER_WORKER_TRACE='1',TJ_COMPILER_PHASE_TRACE='1')
        if a.balanced_ir and rev=='new': env['TJ_COMPILER_BALANCED_IR']='1'
        if a.profile_locks: env.update(TJ_RUNTIME_PROFILE='1',TJ_COMPILER_IR_TRACE='1')
        ll=d/(rev+'.ll');start=time.perf_counter_ns();r=run(['/usr/bin/time','-v' if system=='Linux' else '-l',comps[rev],'emit-ir',src,'-O3','-o',ll],env,roots[rev]);ms=(time.perf_counter_ns()-start)/1e6
        raw=ll.read_bytes();h=hashlib.sha256(normalized(raw)).hexdigest()
        (d/f'{serial:03}-{rev}-{workers}.log').write_text(r.stdout+'\n'+r.stderr)
        if rev not in hashes: shutil.copy2(ll,d/(rev+'-first.ll'))
        if hashes.get(rev,h)!=h:
            save_artifacts(d,'NONDETERMINISTIC IR');raise SystemExit(1)
        hashes[rev]=h
        rss=re.search(r'Maximum resident set size \(kbytes\):\s*(\d+)' if system=='Linux' else r'(\d+)\s+maximum resident set size',r.stderr)
        widths=re.findall(r'render workers=(\d+)',r.stderr);phases,errors=phase_diagnostics(r.stderr,ms)
        if errors:
            invalid_timings.append((rev,workers,serial,errors))
            print(f'INVALID phase timing {rev} run {serial}: {errors}',flush=True)
        if a.profile_locks:
            for k,c,ns,contended in re.findall(r'^TJ profile (runtime_\w+_wait|object_wait|heap_shard_wait) calls=(\d+) total_ns=(\d+)(?: contended=(\d+))?$',r.stderr,re.M):
                print(f'lock profile revision={rev} workers={workers} lock={k} calls={c} acquisition_ns={ns} contended={contended or "unavailable"}',flush=True)
        if not rss: raise RuntimeError('missing peak RSS')
        return ms,int(rss[1])/(1024 if system=='Darwin' else 1),widths[-1] if widths else '?',phases
    for w in a.workers:
        rows={k:[] for k in comps}
        if not a.full:
            for rev in comps:emit(rev,w)
        for i in range(a.trials):
            for rev in (('old','new') if i%2==0 else ('new','old')):
                row=emit(rev,w);rows[rev].append(row)
                if a.full:print(f'full trial={i+1} revision={rev} ms={row[0]:.3f} rss_kib={row[1]:.0f} workers={row[2]} phases={row[3]}',flush=True)
        for rev,rr in rows.items():print(f'workers={w} revision={rev} ms={statistics.median(x[0] for x in rr):.3f} rss_kib={statistics.median(x[1] for x in rr):.0f} effective={rr[-1][2]}',flush=True)
    print(f'Normalized IR hashes={hashes} equal={hashes["old"]==hashes["new"]}',flush=True)
    if not a.full:
        expected=str(sum(6+2*i for i in range(a.groups)))
        for rev in comps:
            exe=d/(rev+'-app');run(['sh',roots[rev]/'dist/scripts/link-native.sh',roots[rev]/'runtime/tj_runtime.c',d/(rev+'.ll'),exe,'-O3'],cwd=roots[rev]);assert run([exe],dict(base,TJ_GC_MODE='generational',TJ_GC_STRESS_EVERY='1')).stdout.strip()==expected
        print(f'Equivalent-work runtime checksum: PASS {expected}',flush=True)
    else:
        # Both outputs must build and run the same compiler smoke operation.
        for rev in comps:
            exe=d/(rev+'-compiler');run(['sh',roots[rev]/'dist/scripts/link-native.sh',roots[rev]/'runtime/tj_runtime.c',d/(rev+'.ll'),exe,'-O3'],cwd=roots[rev]);assert 'OK' in run([exe,'check',old/'examples/hello.tj'],cwd=old).stdout
        print('Full common-input output compilers: PASS (check smoke)',flush=True)
    different=hashes['old']!=hashes['new']
    if different: write_diff(d)
    if invalid_timings or different or artifact_dir:
        (d/'summary.json').write_text(json.dumps({'hashes':hashes,'invalid_phase_timings':invalid_timings},indent=2))
        save_artifacts(d,'Benchmark diagnostics')
    if invalid_timings: raise SystemExit('FAIL: invalid phase timing; do not use this run for qualification')
    if different and not a.allow_ir_differences: raise SystemExit('FAIL: cross-revision normalized IR mismatch; inspect retained IR and diff')
    print('Benchmark qualification: PASS' if not different else 'Benchmark completed with explicitly accepted IR differences',flush=True)
