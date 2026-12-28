#!/usr/bin/env python3
"""Strict O3 execution of additional self-checking language/runtime fixtures.
Each fixture must return success and reach its checked-in final PASS marker.
This is not a substitute for externally driven networking/GUI/CLI tests.
"""
import argparse, json, re, subprocess, tempfile
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from native_strict_cfg_regression import BASE, STRICT, run, detail
# Explicit allowlist: no arbitrary execution of new files in the source tree.
NAMES='''af_network_policy_test af_protocol_validation_test af_scalar_widening_test architecture_backend_test architecture_direct_backend_test architecture_generic_scope_test architecture_iii_generics_test architecture_retained_format_test bt_buffered_frames_test bt_network_test bt_peer_manager_test bt_typed_tracker_test chained_methods_test generic_hygiene_test generic_results_test map_keys_test math_parallel_test native_aggregate_replace_test native_array_mutation_test native_bencode_test native_bytes_test native_call_opt_test native_cfg_call_test native_compound_aggregate_test native_dynamic_sync_test native_gc_roots_test native_gc_parallel_test native_generational_gc_test native_gc_static_barriers_test native_immutable_gate_test native_managed_parallel_test native_map_scale_test native_migration_test native_multiple_reads_test native_nested_loop_control_test native_ownership_test native_parallel_buffers_test native_parallel_test native_parked_io_test native_phase6_broader_regions_test native_phase6_calls_test native_phase6_escape_regions_test native_phase6_root_handoff_test native_poll_many_wait_test native_pool_test native_private_cfg_test native_private_objects_test native_string_fastpath_test native_structured_division_test native_structured_effects_test native_structured_ir_test native_structured_managed_test native_structured_scalar_types_test native_task_cancellation_test native_tasks_test native_traced_payload_test phase_g_precision_test phase_i_json_test python_bytes_methods_test tuple_arity_test typed_results_test web_mvt_test yaml_test'''.split()
# Large map and live-graph fixtures run at a bounded collection interval so
# qualification does not turn the scale test into quadratic full collection.
STRESS = {'native_map_scale_test':'1000', 'native_gc_parallel_test':'1000'}
MARKERS = {'native_gc_parallel_test':b'Native parallel GC live graphs and suspended roots: PASS checksum=8386560', 'native_generational_gc_test':b'Generational GC tasks: PASS checksum=172840'}
# No compatibility reference build: each expected output is an existing test's
# explicit success sentinel, with an independent nonzero exit/FAIL check.
def qualify(task):
    c,profile,name=task;src=Path('examples')/(name+'.tj');row={'case':name,'profile':profile,'emission':False,'link':False,'runs':[],'pass':False}
    m=re.fullmatch(r'println\("([^"\n]*PASS[^"\n]*)"\)',src.read_text().strip().splitlines()[-1].strip())
    if name in MARKERS:expected=MARKERS[name]
    elif m:expected=m[1].encode()
    else:row['diagnostic']='missing expected self-check success marker';return row
    with tempfile.TemporaryDirectory(prefix='tj-strict-selfcheck-') as td:
        d=Path(td);ll=d/'source.ll';exe=d/'program'
        try:
            p=run([c,'emit-ir',src,'-'+profile,'-o',ll],STRICT)
            row['emission']=p.returncode==0 and ll.is_file() and 'text_imports=0 legacy_escape=0' in detail(p)
            if not row['emission']:row['diagnostic']=detail(p);return row
            p=run(['sh','dist/scripts/link-native.sh','runtime/tj_runtime.c',ll,exe,'-'+profile],BASE)
            row['link']=p.returncode==0 and exe.is_file()
            if not row['link']:row['diagnostic']=detail(p);return row
            for mode,stress in [('full','0'),('generational','0'),('full',STRESS.get(name,'10')),('generational',STRESS.get(name,'10'))]:
                r={'mode':mode,'stress':stress,'pass':False};row['runs'].append(r)
                try:
                    p=run([exe],dict(BASE,TJ_GC_MODE=mode,TJ_GC_STRESS_EVERY=stress,TJ_REQUIRE_GC='1'),timeout=120)
                    r['pass']=p.returncode==0 and p.stdout.strip().endswith(expected) and b'FAIL' not in p.stdout
                    if not r['pass']:r['diagnostic']=detail(p)
                except (subprocess.TimeoutExpired,OSError) as e:r['diagnostic']=str(e)
            row['pass']=len(row['runs'])==4 and all(r['pass'] for r in row['runs'])
        except (subprocess.TimeoutExpired,OSError) as e:row['diagnostic']=str(e)
    return row

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('compilers',nargs='+');p.add_argument('--report-json',type=Path);p.add_argument('--jobs',type=int,default=2);p.add_argument('--profiles',nargs='+',default=['O3'],choices=['O0','O1','O2','O3','Os']);p.add_argument('--constructor-lifetimes',action='store_true');p.add_argument('--native-graph',action='store_true');p.add_argument('--cases',nargs='+',choices=NAMES);a=p.parse_args();reports=[]
    if a.native_graph: STRICT['TJ_COMPILER_R25_GRAPH']='1'
    if a.constructor_lifetimes:
        STRICT.update({k:'1' for k in ('TJ_COMPILER_SCALAR_CONSTRUCTOR_IR','TJ_COMPILER_SCALAR_FIELD_IR','TJ_COMPILER_DIRECT_FIELDS','TJ_COMPILER_CLASS_NULL_REUSE','TJ_COMPILER_LOOP_ROOT_LIFETIME','TJ_COMPILER_CROSS_BLOCK_LIFETIME','TJ_COMPILER_PRIVATE_AGGREGATE_CALLS','TJ_COMPILER_NATIVE_AGGREGATE_ABI','TJ_COMPILER_NATIVE_AGGREGATE_REFS','TJ_COMPILER_NATIVE_AGGREGATE_MUTATION')})
    names=a.cases or NAMES
    with ThreadPoolExecutor(max_workers=a.jobs) as pool:
        for c in a.compilers:
            c=str(Path(c).resolve(strict=True));rows=[]
            for future in as_completed([pool.submit(qualify,(c,profile,n)) for profile in a.profiles for n in names]):
                r=future.result();rows.append(r);print(f"{c}: {r['profile']} {r['case']}: {'PASS' if r['pass'] else 'FAIL'}",flush=True)
            reports.append({'compiler':c,'cases':sorted(rows,key=lambda r:(r['profile'],r['case']))})
            if a.report_json:a.report_json.write_text(json.dumps({'schema':1,'constructor_lifetimes':a.constructor_lifetimes,'native_graph':a.native_graph,'reports':reports},indent=2)+'\n')
    if a.report_json:a.report_json.write_text(json.dumps({'schema':1,'constructor_lifetimes':a.constructor_lifetimes,'native_graph':a.native_graph,'reports':reports},indent=2)+'\n')
    return 0 if all(r['pass'] for c in reports for r in c['cases']) else 1
if __name__=='__main__':raise SystemExit(main())
