#!/usr/bin/env python3
"""Measure compilation (emit-ir), not execution of generated programs.

Both compilers receive the same file, module tree, optimization level, and
worker/collector settings. Alternating uninstrumented trials measure wall time
and per-process RSS. A separate profiled emission measures allocations and GC;
profiling must preserve emitted IR. Go and TJ allocation counters have different
semantics, so compare like-for-like compiler implementations across revisions.
"""
import argparse
import hashlib
import json
import os
import platform
import re
import signal
import shutil
import statistics
import subprocess
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

def digest(path):
    with path.open('rb') as f:
        h = hashlib.sha256()
        for data in iter(lambda: f.read(1024 * 1024), b''):
            h.update(data)
        return h.hexdigest()

def metrics(log):
    go = re.search(r'TJ Go compiler profile: requests=(\d+) allocated_bytes=(\d+) gc_pause_ns=(\d+) collections=(\d+)', log)
    if go:
        req, size, pause, count = map(int, go.groups())
        return dict(domain='go-runtime', allocation_requests=req, allocated_bytes=size,
                    gc_pause_ns=pause, collections=count, gc_total_ns=None)
    native = re.search(r'TJ GC allocations: requests=(\d+) requested_payload_bytes=(\d+)', log)
    gc = re.search(r'TJ profile gc_collect calls=(\d+) total_ns=(\d+)', log)
    if native and gc:
        peak = re.search(r'TJ GC memory: observed_peak_payload_bytes=(\d+)', log)
        return dict(domain='tj-managed-runtime', allocation_requests=int(native[1]),
                    allocated_bytes=int(native[2]), gc_total_ns=int(gc[2]),
                    collections=int(gc[1]), gc_pause_ns=None,
                    observed_peak_payload_bytes=int(peak[1]) if peak else None)
    return None

def external_elapsed(log, mac):
    if mac:
        match = re.search(r"^\s*(\d+(?:\.\d+)?)\s+real\s+", log, re.M)
        return float(match[1]) if match else None
    match = re.search(r"Elapsed \(wall clock\) time \(h:mm:ss or m:ss\):\s*([0-9:.]+)", log)
    if not match:
        return None
    result = 0.0
    for field in match[1].split(':'):
        result = result * 60 + float(field)
    return result

def continuous_clock():
    # A suspend-inclusive clock detects elapsed gaps excluded by the
    # monotonic process timer. Darwin's mach_continuous_time is explicit;
    # wall time is only a fallback if that API is unavailable.
    if hasattr(time, 'CLOCK_BOOTTIME'):
        return 'CLOCK_BOOTTIME', lambda: time.clock_gettime(time.CLOCK_BOOTTIME)
    if platform.system() == 'Darwin':
        try:
            import ctypes
            lib = ctypes.CDLL('/usr/lib/libSystem.B.dylib')
            class Timebase(ctypes.Structure):
                _fields_ = [('numer', ctypes.c_uint32), ('denom', ctypes.c_uint32)]
            info = Timebase()
            lib.mach_timebase_info.argtypes = [ctypes.POINTER(Timebase)]
            lib.mach_timebase_info.restype = ctypes.c_int
            clock = lib.mach_continuous_time
            clock.argtypes = []
            clock.restype = ctypes.c_uint64
            if lib.mach_timebase_info(ctypes.byref(info)) == 0 and info.denom:
                scale = info.numer / info.denom / 1e9
                return 'mach_continuous_time', lambda: clock() * scale
        except (OSError, AttributeError):
            pass
    return 'wall_time_fallback', time.time

CONTINUOUS_CLOCK_NAME, continuous_time = continuous_clock()

def timing_check(elapsed, continuous, external):
    tolerance = max(0.10, 0.02 * elapsed)
    reasons = []
    if external is None or abs(external - elapsed) > tolerance:
        reasons.append('external_elapsed_mismatch')
    if continuous < 0 or abs(continuous - elapsed) > tolerance:
        reasons.append('continuous_elapsed_mismatch')
    return reasons

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('compilers', nargs=2, type=Path, help='baseline and candidate executables')
    p.add_argument('--sources', nargs='+', default=['examples/hello.tj','examples/native_cfg_mutable_aggregate_test.tj','selfhost/compiler_driver.tj'])
    p.add_argument('--trials', type=int, default=3)
    p.add_argument('--gc', nargs='+', choices=['full','generational'], default=['full','generational'])
    p.add_argument('--workers', choices=['auto', *map(str,range(1,9))], default='1')
    p.add_argument('--timeout', type=int, default=300)
    p.add_argument('--report-json', type=Path, required=True)
    p.add_argument('--timing-retries', type=int, default=3, help='maximum retries for anomalous successful timed runs')
    p.add_argument('--profile-compilers', nargs=2, type=Path, help='optional separate instrumented baseline and candidate binaries')
    p.add_argument('--candidate-transfer-render', action='store_true', help='enable zero-copy rendering for private fresh-worker graphs only for candidate')
    p.add_argument('--candidate-native-graph', action='store_true', help='enable R25 integrated native graph analyses only for candidate')
    p.add_argument('--candidate-root-graph', action='store_true', help='enable R24 native root interference only for candidate')
    p.add_argument('--candidate-frozen-render', action='store_true', help='enable experimental frozen rendering only for candidate')
    p.add_argument('--require-identical-ir', action='store_true')
    p.add_argument('--require-profile', action='store_true', help='fail if either compiler lacks allocation telemetry')
    p.add_argument('--source-tree', type=Path, default=ROOT, help='common source tree, which may be an older revision')
    p.add_argument('--generate-driver', action='store_true', help='generate the common selfhost compiler driver before benchmarking')
    a=p.parse_args()
    root=a.source_tree.resolve(strict=True)
    if a.generate_driver:
        subprocess.run(['sh','selfhost/build.sh'],cwd=root,check=True)
    if a.trials<1 or a.timeout<1 or a.timing_retries<0: p.error('trials and timeout must be positive')
    compilers=[c.resolve(strict=True) for c in a.compilers]
    profile_compilers=[c.resolve(strict=True) for c in a.profile_compilers] if a.profile_compilers else compilers
    paths=[(root/s).resolve(strict=True) for s in a.sources]
    report=a.report_json.resolve();report.parent.mkdir(parents=True,exist_ok=True)
    logs=report.parent/(report.stem+'-logs'); logs.mkdir(exist_ok=True)
    env={k:v for k,v in os.environ.items() if k == 'TJ_BUILD_SCRIPTS_ROOT' or not k.startswith('TJ_')}
    env.update(LC_ALL='C',TJ_PATH=str(root),TJ_COMPILER_INTERNALS='1',TJ_COMPILER_BACKEND='strict',
               TJ_COMPILER_WORKERS=a.workers,TJ_GC_WORKERS='1',TJ_GC_NURSERY_BYTES='33554432',
               TJ_COMPILER_MEMORY_BUDGET_MB='2048',TJ_REQUIRE_GC='1')
    if a.workers=='1': env.update(TJ_COMPILER_PARALLEL_LOWER='0',TJ_COMPILER_DYNAMIC_WORKERS='0')
    # Fingerprint common source tree (not binaries, timestamps or generated outputs).
    deps=sorted({*root.glob('lib/**/*.tj'),*root.glob('selfhost/**/*.tj'),*paths})
    tree_hash=hashlib.sha256()
    for dep in deps:
        label=str(dep.relative_to(root)) if dep.is_relative_to(root) else str(dep)
        tree_hash.update((label+'\0'+digest(dep)+'\n').encode())
    data=dict(schema=2,continuous_clock=CONTINUOUS_CLOCK_NAME,primary_clock='time.monotonic',platform=platform.platform(),machine=platform.machine(),
              source_tree_sha256=tree_hash.hexdigest(),trials=a.trials,
              compilers=[dict(path=str(c),sha256=digest(c)) for c in compilers],rows=[])
    data['candidate_native_graph']=a.candidate_native_graph
    data['candidate_root_graph']=a.candidate_root_graph
    data['candidate_frozen_render']=a.candidate_frozen_render
    data['candidate_transfer_render']=a.candidate_transfer_render
    data['profile_compilers']=[dict(path=str(c),sha256=digest(c)) for c in profile_compilers]
    data['pass']=False
    def save(): report.write_text(json.dumps(data,indent=2)+'\n')
    def run(c, src, ll, settings, tag, profile=False):
        ll.unlink(missing_ok=True)
        mac=platform.system()=='Darwin'
        command=[shutil.which('time') or '/usr/bin/time', '-l' if mac else '-v',str(c),'emit-ir',str(src),'-O3','-o',str(ll)]
        continuous_start=continuous_time()
        start=time.monotonic()
        with subprocess.Popen(command, cwd=root,env=settings,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,start_new_session=True) as proc:
            try:
                output,_=proc.communicate(timeout=a.timeout);rc=proc.returncode
            except subprocess.TimeoutExpired:
                os.killpg(proc.pid,signal.SIGKILL);output,_=proc.communicate();rc=124
        elapsed=time.monotonic()-start
        continuous_elapsed=continuous_time()-continuous_start
        log=output.decode(errors='replace');(logs/(tag+'.log')).write_text(log)
        rss=re.search(r'(\d+)\s+maximum resident set size' if mac else r'Maximum resident set size \(kbytes\):\s*(\d+)',log)
        ok=rc==0 and ll.is_file() and rss is not None
        external=external_elapsed(log,mac)
        timing_errors=timing_check(elapsed,continuous_elapsed,external)
        record=dict(exit=rc,ok=ok,wall_seconds=elapsed,continuous_seconds=continuous_elapsed,external_seconds=external,timing_valid=not timing_errors,timing_errors=timing_errors,peak_rss_bytes=int(rss[1])*(1 if mac else 1024) if rss else None,
                    ir_sha256=digest(ll) if ok else None)
        if profile:
            record['allocation_profile']=metrics(log)
            record['runtime_profile']={name:dict(calls=int(calls),total_ns=int(ns),contended=int(contended)) for name,calls,ns,contended in re.findall(r'^TJ profile (\w+) calls=(\d+) total_ns=(\d+) contended=(\d+)$',log,re.M)}
            record['packed_profile']={name:dict(calls=int(calls),reader_locks=int(readers),object_locks=int(objects)) for name,calls,readers,objects in re.findall(r'^TJ packed profile (\w+) calls=(\d+) reader_locks=(\d+) object_locks=(\d+)$',log,re.M)}
            record['phases_ms']={k:int(v) for k,v in re.findall(r'^TJ compiler phase: (.*?) ms=(-?\d+)$',log,re.M)}
            record['invalid_phases_ms']={k:v for k,v in record['phases_ms'].items() if v < 0 or v > elapsed*1000+100}
            record['phase_timing_valid']=not record['invalid_phases_ms'] and record['timing_valid']
            record['strict_trace']='text_imports=0 legacy_escape=0' in log
            record['ok']=ok and record['strict_trace'] and (record['allocation_profile'] is not None or not a.require_profile)
        return record
    with tempfile.TemporaryDirectory(prefix='tj-compile-profile-') as tmp:
        ll=Path(tmp)/'output.ll'
        for gc in a.gc:
            settings=dict(env,TJ_GC_MODE=gc)
            if a.candidate_transfer_render:
                # Isolate transfer: hold fused lowering and persistence constant.
                settings.update(TJ_COMPILER_FUSED_LOWER='1',TJ_COMPILER_PERSISTENT_ARENAS='0',TJ_COMPILER_R21_TRANSFER_RENDER='0')
            revision_settings=[dict(settings),dict(settings)]
            overrides={}
            if a.candidate_native_graph:
                overrides['TJ_COMPILER_R25_GRAPH']='1'
            if a.candidate_root_graph:
                overrides['TJ_COMPILER_R24_ROOT_GRAPH']='1'
            if a.candidate_frozen_render:
                overrides['TJ_COMPILER_R20_FROZEN_RENDER']='1'
            if a.candidate_transfer_render:
                overrides['TJ_COMPILER_R21_TRANSFER_RENDER']='1'
            revision_settings[1].update(overrides)
            for src in paths:
                row=dict(source=str(src),source_sha256=digest(src),collector=gc,
                         candidate_overrides=overrides,
                         settings={k:v for k,v in settings.items() if k.startswith('TJ_')},runs=[],profiles=[],rejected_timing_runs=[])
                data['rows'].append(row); prefix=str(len(data['rows']))
                for trial in range(a.trials):
                    for rev in ((0,1) if trial%2==0 else (1,0)):
                        for attempt in range(a.timing_retries+1):
                            r=run(compilers[rev],src,ll,revision_settings[rev],f'{prefix}-{trial}-{rev}-{attempt}')
                            r.update(revision=rev,trial=trial+1,attempt=attempt+1)
                            if not r['ok'] or r['timing_valid'] or attempt==a.timing_retries:
                                break
                            row['rejected_timing_runs'].append(r);save()
                        r['ok']=r['ok'] and r['timing_valid']
                        row['runs'].append(r);save()
                        print(src.name,gc,rev,trial+1,round(r['wall_seconds'],3),'PASS' if r['ok'] else 'FAIL',flush=True)
                for rev in (0,1):
                    r=run(profile_compilers[rev],src,ll,dict(revision_settings[rev],TJ_RUNTIME_PROFILE='1',TJ_GO_COMPILER_PROFILE='1',TJ_COMPILER_PHASE_TRACE='1',TJ_COMPILER_FINAL_TRACE='1'),f'{prefix}-profile-{rev}',True)
                    r['revision']=rev;row['profiles'].append(r)
                hashes=[{r['ir_sha256'] for r in row['runs']+row['profiles']+row['rejected_timing_runs'] if r['revision']==rev} for rev in (0,1)]
                row['cross_revision_ir_equal']=hashes[0]==hashes[1]
                row['pass']=all(r['ok'] for r in row['runs']+row['profiles']) and all(len(h)==1 and None not in h for h in hashes) and (not a.require_identical_ir or row['cross_revision_ir_equal'])
                if row['pass']:
                    row['median']={str(rev):{key:statistics.median(r[key] for r in row['runs'] if r['revision']==rev) for key in ('wall_seconds','peak_rss_bytes')} for rev in (0,1)}
                print('profile',src.name,gc,'PASS' if row['pass'] else 'FAIL',row.get('median'),flush=True);save()
    data['rejected_timing_runs']=sum(len(row['rejected_timing_runs']) for row in data['rows'])
    data['invalid_profile_timings']=sum(not r['phase_timing_valid'] for row in data['rows'] for r in row['profiles'])
    data['pass']=bool(data['rows']) and all(row['pass'] for row in data['rows']);save()
    return 0 if data['pass'] else 1

if __name__=='__main__': raise SystemExit(main())
