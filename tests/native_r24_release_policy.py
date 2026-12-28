#!/usr/bin/env python3
"""Synthetic fixtures exercise release validator decisions; never actual release evidence."""
import importlib.util,json,pathlib,tempfile,copy
root=pathlib.Path(__file__).resolve().parents[1];spec=importlib.util.spec_from_file_location('gate',root/'scripts/release/verify-release-evidence.py');g=importlib.util.module_from_spec(spec);spec.loader.exec_module(g)
policy=json.loads((root/'docs/releases/RELEASE_POLICY.json').read_text())
with tempfile.TemporaryDirectory() as td:
    d=pathlib.Path(td);q=d/'qualification';q.mkdir();p=d/'report.json'
    for path in [q/'tjc-stage2-rebuilt',q/'rebuilt.ll',d/'baseline-timed',d/'candidate-timed',d/'baseline-profile']:path.write_bytes(path.name.encode())
    for name in ('lib/a.tj','selfhost/compiler_driver.tj'):
        f=d/'common-source'/name;f.parent.mkdir(parents=True,exist_ok=True);f.write_text(name)
    tree,driver=g.verify_common_source(d)
    (d/'candidate-build.json').write_text(json.dumps(dict(schema=1,optimization='-O3',packed_profile=0,lto=0,rebuilt_ir_sha256=g.sha(q/'rebuilt.ll'),profile_sha256=g.sha(q/'tjc-stage2-rebuilt'),timed_sha256=g.sha(d/'candidate-timed'),runtime_sha256=g.sha(root/'runtime/tj_runtime.c'),linker_sha256=g.sha(root/'dist/scripts/link-native.sh'))))
    data={'schema':2,'pass':True,'trials':7,'platform':'macOS-26.6.2-arm64-arm-64bit-Mach-O','rejected_timing_runs':0,'invalid_profile_timings':0,'compilers':[{'sha256':g.sha(d/'baseline-timed')},{'sha256':g.sha(d/'candidate-timed')}],'profile_compilers':[{'sha256':g.sha(d/'baseline-profile')},{'sha256':g.sha(q/'tjc-stage2-rebuilt')}],'source_tree_sha256':tree,'rows':[]}
    for gc in ['full','generational']:
        r={'pass':True,'source':'/fixture/selfhost/compiler_driver.tj','source_sha256':driver,'collector':gc,'settings':{'TJ_COMPILER_WORKERS':'1','TJ_COMPILER_BACKEND':'strict'},'candidate_overrides':{},'rejected_timing_runs':[],'runs':[],'profiles':[]}
        for rev in (0,1):
            rec={'revision':rev,'ok':True,'exit':0,'timing_valid':True,'wall_seconds':2.5,'peak_rss_bytes':100000000,'ir_sha256':'fixture'+str(rev)}
            r['runs'].extend(dict(rec,trial=i+1) for i in range(7));r['profiles'].append(dict(rec,strict_trace=True,phase_timing_valid=True,allocation_profile={'domain':'tj-managed-runtime','allocation_requests':1000000,'allocated_bytes':200000000},runtime_profile={'runtime_reader_wait':{'calls':10000000},'object_wait':{'calls':10000000}}))
        data['rows'].append(r)
    def check(x):p.write_text(json.dumps(x));return g.validate_perf(p,q,'Darwin','1',policy)
    assert check(data)==tree
    assert g.platform_family('Darwin')=='Darwin' and g.platform_family('Linux-6.1-x86_64')=='Linux'
    assert g.platform_family('macOSfake') is None
    mutations=[lambda x:x.update(pass_=False),lambda x:x.update(rejected_timing_runs=1),lambda x:x['rows'].pop(),lambda x:x['rows'][0]['runs'].pop(),lambda x:x['compilers'][1].update(sha256='bad'),lambda x:x['rows'][0]['profiles'][1]['allocation_profile'].update(allocated_bytes=250000000),lambda x:x['rows'][0]['profiles'][1].update(phase_timing_valid=False),lambda x:x['rows'][0]['runs'][7].update(ir_sha256='bad')]
    # First mutation targets the actual pass field (not the Python keyword).
    mutations[0]=lambda x:x.update({'pass':False})
    mutations += [lambda x:x.update(platform='Linux-6.1-x86_64'),lambda x:x.update(source_tree_sha256='bad'),lambda x:x['rows'][0].update(source_sha256='bad'),lambda x:x.update(candidate_native_graph=True)]
    for mutate in mutations:
        x=copy.deepcopy(data);mutate(x)
        try:check(x)
        except ValueError:pass
        else:raise AssertionError('invalid report accepted')
    (d/'common-source/lib/a.tj').write_text('changed')
    try: check(data)
    except ValueError: pass
    else: raise AssertionError('changed source accepted')
    (d/'common-source/lib/a.tj').write_text('lib/a.tj')
    (q/'rebuilt.ll').write_text('changed')
    try: check(data)
    except ValueError: pass
    else: raise AssertionError('changed qualified IR accepted')
print('R25 release policy: actual macOS platform spelling + 14 rejected negative fixtures PASS')
