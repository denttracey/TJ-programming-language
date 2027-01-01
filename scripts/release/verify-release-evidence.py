#!/usr/bin/env python3
"""Fail closed on missing platform, correctness, security, or performance evidence.
Evidence is local CI/test output, not a cryptographic attestation by an external auditor.
"""
import argparse, hashlib, json, math, pathlib, statistics, sys
ROOT=pathlib.Path(__file__).resolve().parents[2]
REQUIRED={'native-gui-backends','graph-strict-coverage','manifest','r26-workspace','formatting','go-test','r231-parallel-runtime-asan','r231-parallel-gc-tsan','r231-native-install-security','r24-artifacts','r24-cache-integrity','r24-release-policy-unit','r24-root-graph-full','r24-root-graph-generational','r24-root-graph-model-tjc-stage0','r24-root-graph-model-tjc-stage2-rebuilt','ir-parity','binary-parity','enabled-ir-parity','enabled-binary-parity','strict-coverage','enabled-strict-coverage','enabled-selfcheck-execution','enabled-native-sanitizers','enabled-gui','enabled-network','nightly','qualification_complete','r25-graph-full','r25-graph-generational','r25-graph-model-tjc-stage0','r25-graph-model-tjc-stage2-rebuilt','r25-graph-selfhost-emit','r25-graph-selfhost-parity','r25-graph-execution','r25-malformed-source-fuzz'}

REQUIRED.update({'direct-reference-return', 'direct-reference-return-sanitizers', 'source-allocations', 'temporary-lifetimes', 'virtual-dispatch', 'collection-mutation', 'phase5-native', 'phase5-automatic', 'phase6-ffi'})

def sha(p):
    h=hashlib.sha256()
    with p.open('rb') as f:
        for chunk in iter(lambda:f.read(1048576),b''):h.update(chunk)
    return h.hexdigest()

def require(ok,msg):
    if not ok: raise ValueError(msg)

def platform_family(value):
    # platform.platform() emits macOS-... on Darwin, uname emits Darwin.
    if isinstance(value,str):
        prefix=value.split('-',1)[0].lower()
        if prefix in ('darwin','macos'): return 'Darwin'
        if prefix=='linux': return 'Linux'
    return None

def verify_common_source(folder):
    root=folder/'common-source'
    require(root.is_dir() and not root.is_symlink(),f'{folder}: common source bundle missing')
    files=[]
    for sub in ('lib','selfhost'):
        d=root/sub; require(d.is_dir() and not d.is_symlink(),f'{d}: missing source directory')
        for dep in d.rglob('*'):
            require(not dep.is_symlink(),f'{dep}: symlink in comparison source')
            if dep.is_file() and dep.suffix=='.tj': files.append(dep)
    driver=root/'selfhost/compiler_driver.tj'
    require(driver in files and any(p.is_relative_to(root/'lib') for p in files),f'{root}: incomplete source bundle')
    h=hashlib.sha256()
    for dep in sorted(files): h.update((dep.relative_to(root).as_posix()+'\0'+sha(dep)+'\n').encode())
    return h.hexdigest(),sha(driver)

def verify_build_record(folder,q):
    record=json.loads((folder/'candidate-build.json').read_text())
    require(record.get('schema')==1 and record.get('optimization')=='-O3' and record.get('packed_profile')==0 and record.get('lto')==0,f'{folder}: invalid timed build configuration')
    require(record.get('rebuilt_ir_sha256')==sha(q/'rebuilt.ll'),f'{folder}: timed build IR differs from qualified IR')
    require(record.get('profile_sha256')==sha(q/'tjc-stage2-rebuilt'),f'{folder}: timed build profile compiler differs')
    require(record.get('timed_sha256')==sha(folder/'candidate-timed'),f'{folder}: timed build binary differs')
    require(record.get('runtime_sha256')==sha(ROOT/'runtime/tj_runtime.c') and record.get('linker_sha256')==sha(ROOT/'dist/scripts/link-native.sh'),f'{folder}: timed build inputs differ from shipped source')

def validate_perf(path, q, platform_name, workers, policy):
    j=json.loads(path.read_text()); require(j['schema']==2 and j['pass'] and j['trials']>=policy['min_trials'],f'{path}: incomplete benchmark')
    require(platform_family(j['platform'])==platform_name,f'{path}: wrong platform')
    source_hash,driver_hash=verify_common_source(path.parent)
    require(j.get('source_tree_sha256')==source_hash,f'{path}: common source contents differ')
    verify_build_record(path.parent,q)
    require(not j.get('candidate_frozen_render') and not j.get('candidate_transfer_render') and not j.get('candidate_root_graph') and not j.get('candidate_native_graph'),f'{path}: not a default comparison')
    require(j.get('rejected_timing_runs')==0 and j.get('invalid_profile_timings')==0,f'{path}: invalid timing')
    # Each benchmark must bind the instrumented candidate to this nightly's binary.
    require(j['profile_compilers'][1]['sha256']==sha(q/'tjc-stage2-rebuilt'),f'{path}: candidate profiling binary differs from nightly')
    # Verify the exact timed and baseline binaries supplied alongside the reports.
    for i,name in enumerate(['baseline-timed','candidate-timed']):
        require(j['compilers'][i]['sha256']==sha(path.parent/name),f'{path}: {name} hash mismatch')
    require(j['profile_compilers'][0]['sha256']==sha(path.parent/'baseline-profile'),f'{path}: baseline profiling binary hash mismatch')
    rows=[r for r in j['rows'] if r['source'].endswith('/selfhost/compiler_driver.tj')]
    require(len(rows)==2 and {r['collector'] for r in rows}=={'full','generational'},f'{path}: missing selfhost collector matrix')
    for r in rows:
        require(r.get('source_sha256')==driver_hash,f'{path}: benchmark driver differs from archived source')
        require(r['pass'] and r['settings']['TJ_COMPILER_WORKERS']==workers and r['settings']['TJ_COMPILER_BACKEND']=='strict' and not r['candidate_overrides'],f'{path}: wrong benchmark settings')
        require(not r['rejected_timing_runs'],f'{path}: rejected timings')
        values=[]; metrics=[]
        for rev in (0,1):
            rr=[x for x in r['runs'] if x['revision']==rev]
            pp=[x for x in r['profiles'] if x['revision']==rev]
            require(len(rr)==j['trials'] and {x['trial'] for x in rr}==set(range(1,j['trials']+1)) and len(pp)==1,f'{path}: missing trial/profile')
            require(all(x['ok'] and x['exit']==0 and x['timing_valid'] and math.isfinite(x['wall_seconds']) and x['wall_seconds']>0 and x['peak_rss_bytes']>0 for x in rr),f'{path}: invalid timed trial')
            p=pp[0];require(p['ok'] and p['exit']==0 and p['strict_trace'] and p['phase_timing_valid'],f'{path}: invalid profile')
            hashes={x['ir_sha256'] for x in rr+pp};require(len(hashes)==1 and None not in hashes,f'{path}: nondeterministic IR')
            a=p['allocation_profile'];require(a['domain']=='tj-managed-runtime',f'{path}: incorrect allocation domain')
            locks=sum(p['runtime_profile'][k]['calls'] for k in ('runtime_reader_wait','object_wait'))
            values.append({'seconds':statistics.median(x['wall_seconds'] for x in rr),'rss':statistics.median(x['peak_rss_bytes'] for x in rr),'allocations':a['allocation_requests'],'bytes':a['allocated_bytes'],'locks':locks})
        for name in values[0]:
            old,new=values[0][name],values[1][name]
            require(old>=0 and new>=0 and (name=='locks' or (old>0 and new>0)) and new<=old*(1+policy['max_relative_regression']),f'{platform_name}/{workers}/{r["collector"]}: {name} regression {old} -> {new}')
        if platform_name=='Darwin' and r['collector']=='full':
            for metric,target in policy['darwin_targets'][workers].items():
                require(values[1][metric]<=target,f'Darwin/{workers}: {metric} target unmet ({values[1][metric]} > {target})')
    return j['source_tree_sha256']

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('evidence',nargs=2,type=pathlib.Path,help='two platform evidence directories, each containing qualification/ and performance/');a=p.parse_args()
    policy=json.loads((ROOT/'docs/releases/RELEASE_POLICY.json').read_text());manifest=ROOT/'docs/releases/CONSOLIDATED_MANIFEST.json';seen=set();source_hashes=set()
    for d in a.evidence:
        q=d/'qualification';pf=d/'performance'
        if not q.is_dir():
            matches=list((d/'tj-src/verification').glob('consolidated.*/status.tsv'));require(len(matches)==1,f'{d}: expected one qualification directory');q=matches[0].parent
        lines=(q/'status.tsv').read_text().splitlines();status={}
        for line in lines:
            k,v=line.split('\t',1);require(k not in status,f'{q}: duplicate gate {k}');status[k]=v
        require(status.get('overall')=='0' and status.get('scope','').startswith('nightly automated'),f'{q}: not a complete nightly')
        require(REQUIRED<=status.keys() and all(status[k]=='PASS' for k in REQUIRED),f'{q}: required gates missing/failed: {sorted(k for k in REQUIRED if status.get(k)!="PASS")}')
        require(all(v=='PASS' for k,v in status.items() if k not in ('scope','overall')),f'{q}: nonpassing gate')
        for report in ('strict-coverage.json','enabled-strict-coverage.json','graph-strict-coverage.json'):
            strict=json.loads((q/report).read_text())
            require(strict.get('native_graph') is (report=='graph-strict-coverage.json'), f'{q}: incorrect graph mode in {report}')
            require(strict.get('constructor_lifetimes') is (report=='enabled-strict-coverage.json'), f'{q}: incorrect lifetime mode in {report}')
            require(len(strict['reports'])==2 and all(r['total']==policy['strict_corpus_count'] and r['passed']==r['total'] and len(r['entries'])==r['total'] and all(e['pass'] for e in r['entries']) for r in strict['reports']),f'{q}: incomplete strict coverage')
        require((q/'source-manifest.sha256').read_text().strip()==sha(manifest),f'{q}: source revision differs')
        platform_name=(q/'platform.txt').read_text().split()[0];require(platform_name in ('Darwin','Linux') and platform_name not in seen,f'{q}: platform missing or repeated');seen.add(platform_name)
        h1=validate_perf(pf/'revision-1.json',q,platform_name,'1',policy)
        h2=validate_perf(pf/'revision-auto.json',q,platform_name,'auto',policy)
        require(h1==h2,f'{pf}: comparison source differs between worker modes');source_hashes.add(h1)
        print(f'{platform_name}: correctness, security and performance gates PASS')
    require(seen=={'Darwin','Linux'},'both Linux and Darwin required')
    require(len(source_hashes)==1,'platforms used different benchmark source trees')
    print('Release evidence: PASS')
if __name__=='__main__':
    try: main()
    except (ValueError,KeyError,TypeError,OSError,IndexError,AttributeError) as e:
        print('RELEASE BLOCKED:',e,file=sys.stderr);sys.exit(1)
