#!/usr/bin/env python3
"""Controlled compiler-revision comparison on an identical mixed source corpus.

Run on an idle machine: python3 bench/native_phase6_compiler_bench.py OLD NEW
Both compiler executables must support -O3. Each compiler receives the same
source, environment, output path and alternating trial order. IR is expected
to differ across revisions; it must be deterministic within each revision.
Checksums are independently calculated. Peak RSS is measured per process with
/usr/bin/time, when supported, rather than using cumulative child RSS.
"""
import argparse, hashlib, json, os, pathlib, platform, re, statistics, subprocess, tempfile, time
P=argparse.ArgumentParser(description=__doc__)
P.add_argument('old');P.add_argument('new');P.add_argument('--trials',type=int,default=5);P.add_argument('--groups',type=int,default=40)
P.add_argument('--compiler-source',help='benchmark a generated selfhost/compiler_driver.tj instead of the mixed corpus')
P.add_argument('--pointer-corpus',action='store_true',help='include exception-bearing fallback array/map literals')
P.add_argument('--require-identical-ir',action='store_true',help='require old/new emitted IR equality for semantics-neutral changes')
P.add_argument('--collector',choices=('full','generational'),default='full')
P.add_argument('--nursery-bytes',type=int,default=134217728)
P.add_argument('--timeout',type=int,default=600)
P.add_argument('--heap-min-bytes',type=int,help='same explicit full-heap minimum for both revisions')
P.add_argument('--workers',default='1',help='same compiler worker setting for both revisions (1..8 or auto)')
P.add_argument('--report-json',type=pathlib.Path,help='save all trial rows, digests, checksums and memory profiles')
P.add_argument('--profile-sites',action='store_true',help='separate untimed runtime C allocation-site counters')
P.add_argument('--profile-memory',action='store_true',help='separate untimed runtime allocation profile after measured trials')
P.add_argument('--ablate-storage',action='store_true',help='disable compact values and batched serial sweep for the first compiler only; use the same new compiler twice to isolate runtime changes')
P.add_argument('--ablate-value-cache',action='store_true',help='Disable compiler immutable value cache for first revision only (use same executable twice)')
P.add_argument('--ablate-finalization',action='store_true',help='Use reference textual finalization for revision zero (same compiler binary isolates pass cost)')
P.add_argument('--ablate-direct-metadata',action='store_true',help='Use reference metadata discovery for revision zero (same compiler isolates direct typed metadata)')
P.add_argument('--ablate-extended-typed',action='store_true',help='Compare legacy coverage with experimental typed instruction expansion; IR may differ')
P.add_argument('--ablate-retained-target',action='store_true',help='Compare expanded reference renderer with retained native target records; requires identical IR')
P.add_argument('--ablate-target-render',action='store_true',help='Compare original and optimized retained renderers on the same binary; identical IR required')
P.add_argument('--critical-ablation',choices=('scope','catalog','both','fields'),help='compare one experimental path off/on; pass the same candidate twice')
P.add_argument('--extended-typed',action='store_true',help='Enable experimental typed instruction coverage for both revisions')
P.add_argument('--finalization-trace',action='store_true',help='Record detailed finalization subphase timings')
a=P.parse_args(); assert a.trials>=3 and a.groups>=1
assert a.workers in ("auto",*map(str,range(1,9)))
report_path=a.report_json.resolve() if a.report_json else None
compilers=[pathlib.Path(x).resolve(strict=True) for x in (a.old,a.new)]
os.chdir(pathlib.Path(__file__).resolve().parents[1]);base={k:v for k,v in os.environ.items() if k in ("TJ_CACHE_DIR", "TJ_BUILD_SCRIPTS_ROOT") or not k.startswith('TJ_')};base['TJ_COMPILER_INTERNALS']='1';base['TJ_PATH']=str(pathlib.Path.cwd())
# Keep the collector fixed in this compiler comparison. Compile stage tracing
# is measured in both modes; Stage 0 may not expose individual phase timings.
env=dict(base,TJ_GC_MODE=a.collector,TJ_COMPILER_PHASE_TRACE='1',TJ_COMPILER_WORKERS=a.workers)
if a.collector=='generational':env['TJ_GC_NURSERY_BYTES']=str(a.nursery_bytes)
if a.heap_min_bytes is not None:
    assert a.heap_min_bytes>=4096
    env['TJ_GC_MIN_BYTES']=str(a.heap_min_bytes)
envs=[env.copy(),env.copy()]
if a.critical_ablation:
    assert compilers[0]==compilers[1], 'use the same compiler for critical ablation'
    flags={'scope':('TJ_COMPILER_SCOPE_REUSE',),'catalog':('TJ_COMPILER_SIGNATURE_CATALOG',),'both':('TJ_COMPILER_SCOPE_REUSE','TJ_COMPILER_SIGNATURE_CATALOG'),'fields':('TJ_UNBOXED_FIELDS',)}[a.critical_ablation]
    for i,settings in enumerate(envs):settings.update({flag:str(i) for flag in flags})
    a.require_identical_ir=True
if a.ablate_storage:envs[0].update(TJ_COMPACT_VALUES='0',TJ_GC_BATCH_SERIAL_SWEEP='0')
if a.ablate_value_cache:envs[0].update(TJ_COMPILER_VALUE_CACHE='0');envs[1].update(TJ_COMPILER_VALUE_CACHE='1')
if a.ablate_finalization:envs[0].update(TJ_COMPILER_INDEXED_FINALIZE='0');envs[1].update(TJ_COMPILER_INDEXED_FINALIZE='1')
if a.ablate_direct_metadata:envs[0].update(TJ_COMPILER_DIRECT_METADATA='0');envs[1].update(TJ_COMPILER_DIRECT_METADATA='1')
if a.extended_typed:
    for settings in envs:settings['TJ_COMPILER_EXTENDED_TYPED']='1'
if a.ablate_extended_typed:envs[0].update(TJ_COMPILER_EXTENDED_TYPED='0');envs[1].update(TJ_COMPILER_EXTENDED_TYPED='1')
if a.ablate_retained_target:
    envs[0].update(TJ_COMPILER_EXTENDED_TYPED='1',TJ_COMPILER_RETAIN_TARGET='0')
    envs[1].update(TJ_COMPILER_EXTENDED_TYPED='1',TJ_COMPILER_RETAIN_TARGET='1')
    a.require_identical_ir=True
if a.ablate_target_render:
    assert not a.ablate_retained_target, 'choose one renderer ablation'
    for i,settings in enumerate(envs):settings.update(TJ_COMPILER_EXTENDED_TYPED='1',TJ_COMPILER_RETAIN_TARGET='1',TJ_COMPILER_TARGET_FAST_RENDER=('0' if i==0 else '2'))
    a.require_identical_ir=True
if a.finalization_trace:
    for settings in envs:settings['TJ_COMPILER_FINAL_TRACE']='1'
source=['struct Cell:\n    value: int\n    label: string\n']; expected=0; calls=[]
for i in range(a.groups):
    source += [f'fn leaf{i}(n: int, factor: int) -> int:\n    return n * factor + {i}\n',
               f'fn scalar{i}(n: int) -> int:\n    return leaf{i}(n, 7) + leaf{i}(n, 3)\n',
               f'fn choose{i}(n: int, flag: bool) -> int:\n    if flag:\n        return n * 3 + {i}\n    return n + 7\n',
               f'fn cfg{i}(n: int, flag: bool) -> int:\n    return choose{i}(n, true) + choose{i}(n, flag)\n',
               f'fn bounds{i}(n: int) -> int:\n    if n < 5:\n        if n < 10:\n            return n + {i}\n        return 99\n    return n - {i}\n',
               f'fn managed{i}(n: int) -> int:\n    let c = Cell{{value: n + {i}, label: "cell"}}\n    return c.value\n']
    if a.pointer_corpus:
        source.append(f'fn pointers{i}(n: int) -> int:\n    try:\n        let values = []int{{n, n+1, n+2, n+3}}\n        let lookup: map[string]int = {{"a":n, "b":n+1, "c":n+2}}\n        return values[1]+lookup["c"]\n    catch err: string:\n        return -1\n')
    x=i%11;flag=i%2==0
    calls += [f'    checksum += scalar{i}({x}) + cfg{i}({x}, {str(flag).lower()}) + bounds{i}({x}) + managed{i}({x})']
    expected+=10*x+2*i+(3*x+i)+(3*x+i if flag else x+7)+(x+i if x<5 else x-i)+x+i
    if a.pointer_corpus:
        calls.append(f'    checksum += pointers{i}({x})')
        expected+=2*x+3
source += ['fn main():','    var checksum = 0',*calls,'    println(checksum)']

def emit(compiler,src,out,settings):
    system=platform.system();timebin=pathlib.Path('/usr/bin/time')
    wrapper=([str(timebin),'-v'] if system=='Linux' else [str(timebin),'-l'] if system=='Darwin' else []) if timebin.exists() else []
    start=time.perf_counter();p=subprocess.run([*wrapper,str(compiler),'emit-ir',str(src),'-O3','-o',str(out)],env=settings,capture_output=True,text=True,timeout=a.timeout,check=True);elapsed=(time.perf_counter()-start)*1000
    rss=None
    if system=='Linux':
        m=re.search(r'Maximum resident set size \(kbytes\):\s*(\d+)',p.stderr)
        if m:rss=int(m[1])
    elif system=='Darwin':
        m=re.search(r'(\d+)\s+maximum resident set size',p.stderr)
        if m:rss=int(m[1])/1024
    phases={name:int(ms) for name,ms in re.findall(r'TJ compiler phase: ([^\n=]+?) ms=(\d+)',p.stderr)}
    phases.update({"finalization "+name:int(ms) for name,ms in re.findall(r"TJ finalization ([^\n=]+?) ms=(\d+)",p.stderr)})
    return elapsed,rss,phases,hashlib.sha256(out.read_bytes()).hexdigest()

with tempfile.TemporaryDirectory(prefix='tj-phase6-overhead-') as td:
    d=pathlib.Path(td);probe=d/'corpus.tj';out=d/'corpus.ll';probe.write_text('\n'.join(source)+'\n')
    src=pathlib.Path(a.compiler_source).resolve(strict=True) if a.compiler_source else probe
    results=[[],[]];digests=[None,None];sizes=[None,None];bins=[]
    print(f'Identical source SHA256={hashlib.sha256(src.read_bytes()).hexdigest()} source={"selfhost" if a.compiler_source else "mixed-corpus"} probe_functions={(7 if a.pointer_corpus else 6)*a.groups+1} probe_checksum={expected}; -O3; GC={a.collector}; workers={a.workers}; warm-up + {a.trials} alternating trials',flush=True)
    for i,c in enumerate(compilers):emit(c,src,out,envs[i])
    for trial in range(a.trials):
        for i in ((0,1) if trial%2==0 else (1,0)):
            row=emit(compilers[i],src,out,envs[i]);results[i].append(row)
            assert digests[i] in (None,row[3]),'nondeterministic IR';digests[i]=row[3]
            print(f'trial={trial+1} revision={i} emit_ms={row[0]:.3f} rss_kib={row[1]} phases={row[2]}',flush=True)
    # Do not compile/link/run the probe between measured trials. Replay each
    # output and require the measured hash before verification.
    for i,c in enumerate(compilers):
        row=emit(c,src,out,envs[i]);assert row[3]==digests[i], 'verification replay changed IR'
        exe=d/f'corpus{i}';sizes[i]=out.stat().st_size
        subprocess.run(['sh','dist/scripts/link-native.sh','runtime/tj_runtime.c',str(out),str(exe),'-O3'],env=base,check=True,capture_output=True,timeout=180)
        bins.append((i,exe.stat().st_size))
        if a.compiler_source:
            program_ir=d/f'probe{i}.ll';program=d/f'probe{i}'
            subprocess.run([str(exe),'emit-ir',str(probe),'-O3','-o',str(program_ir)],env=env,check=True,capture_output=True,timeout=a.timeout)
            subprocess.run(['sh','dist/scripts/link-native.sh','runtime/tj_runtime.c',str(program_ir),str(program),'-O3'],env=base,check=True,capture_output=True,timeout=180)
            exe=program
        for gc in ('full','generational'):
            actual=subprocess.check_output([str(exe)],env=dict(base,TJ_GC_MODE=gc,TJ_GC_STRESS_EVERY='5'),text=True,timeout=180).strip()
            assert actual==str(expected),(i,gc,actual,expected)
    for i,c in enumerate(compilers):
        rows=results[i];rss=[r[1] for r in rows if r[1] is not None];phase_names=sorted(set.intersection(*(set(r[2]) for r in rows)))
        phases={name:statistics.median(r[2][name] for r in rows) for name in phase_names}
        print(f'{c}: median_emit_ms={statistics.median(r[0] for r in rows):.3f} median_rss_kib={statistics.median(rss) if rss else "unavailable"} phases={phases} ir_bytes={sizes[i]} exe_bytes={dict(bins)[i]} ir_sha256={digests[i]}',flush=True)
    if a.require_identical_ir: assert digests[0]==digests[1], 'cross-revision IR differs'
    print(f'Compiler revision equivalent-work benchmark: PASS; cross-revision IR equal={digests[0]==digests[1]}')
    profiles=[None,None]
    if a.profile_memory or a.profile_sites:
        # Do not enable the allocation counters during the timed trials.
        for i,c in enumerate(compilers):
            settings=dict(envs[i],TJ_RUNTIME_PROFILE='1')
            if a.profile_sites:settings['TJ_ALLOC_SITE_PROFILE']='1'
            r=subprocess.run([str(c),'emit-ir',str(src),'-O3','-o',str(out)],env=settings,capture_output=True,text=True,check=True,timeout=a.timeout)
            assert hashlib.sha256(out.read_bytes()).hexdigest()==digests[i],'profiling changed emitted IR'
            lines=[line for line in r.stderr.splitlines() if line.startswith(('TJ GC memory:','TJ GC allocations:','TJ profile gc_collect ','TJ GC generations:','TJ compiler cache:'))]
            if a.profile_sites:
                lines.extend(line for line in r.stderr.splitlines() if line.startswith('TJ alloc site '))
                assert any(line.startswith('TJ alloc site total ') for line in lines), 'allocation site profile missing'
            profiles[i]=lines
            print(f'revision={i} separate memory profile: '+(' | '.join(line for line in lines if not line.startswith('TJ alloc site line=')) if lines else 'unavailable in this compiler runtime'),flush=True)

    if report_path:
        report={"schema":1,"platform":platform.platform(),"source_sha256":hashlib.sha256(src.read_bytes()).hexdigest(),"groups":a.groups,"pointer_corpus":a.pointer_corpus,"compiler_source":bool(a.compiler_source),"collector":a.collector,"nursery_bytes":a.nursery_bytes,"workers":a.workers,"ablate_value_cache":a.ablate_value_cache,"ablate_finalization":a.ablate_finalization,"ablate_direct_metadata":a.ablate_direct_metadata,"ablate_extended_typed":a.ablate_extended_typed,"extended_typed":a.extended_typed,"ablate_retained_target":a.ablate_retained_target,"ablate_target_render":a.ablate_target_render,"finalization_trace":a.finalization_trace,"critical_ablation":a.critical_ablation,"effective_tj_settings":[{k:v for k,v in e.items() if k.startswith("TJ_")} for e in envs],"profile_sites":a.profile_sites,"checksum":expected,"revisions":[{"compiler":str(c),"sha256":hashlib.sha256(c.read_bytes()).hexdigest(),"ir_sha256":digests[i],"ir_bytes":sizes[i],"exe_bytes":dict(bins)[i],"trials":[{"emit_ms":r[0],"rss_kib":r[1],"phases":r[2]} for r in results[i]],"memory_profile":profiles[i]} for i,c in enumerate(compilers)]}
        report_path.parent.mkdir(parents=True,exist_ok=True)
        report_path.write_text(json.dumps(report,indent=2)+"\n")
        print(f'Benchmark report: {report_path}',flush=True)
