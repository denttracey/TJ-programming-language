#!/usr/bin/env python3
"""Bounded, two-compiler example execution audit. Fixture-dependent entries are
reported separately, never counted as passed merely because they compile."""
import argparse, concurrent.futures, json, os, pathlib, re, shutil, subprocess, tempfile, time
ROOT=pathlib.Path(__file__).resolve().parents[1]
FILE_ARGS={'bt_dht_expiration_test':'file','bt_multifile_disk_binary_test':'directory','native_blocking_io_test':'file','native_bytearray_test':'file','phase_i_hardening_test':'directory'}
# These need peer/server/socket/event fixtures, rather than arbitrary arguments.
FIXTURE={'bt_async_event_loop_test','bt_dht_cache_test','bt_dht_maintenance_test','bt_dht_routing_test','bt_dht_test','bt_download_peer_test','bt_dual_stack_test','bt_handshake_fairness_test','bt_http_async_batch_test','bt_http_tracker_test','bt_https_tracker_test','bt_net_managed_test','bt_nonblocking_transport_test','bt_peer_connection_test','bt_peer_event_order_test','bt_peer_session_test','bt_poll_fairness_test','bt_tracker_timeout_test','bt_udp_tracker_test','native_binary_io_test','native_blocking_socket_test','native_poll_many_ready_test','native_reactor_test','phase_i_dns_test','phase_i_tcp_test','phase_i_http_client','phase_i_tls_client','phase_i_tls_context_test','native_gui_events','native_gui_multi_events','native_gui_bench','tj-native-gui','tj-torrent-native-gui','tj-web-demo'}
LIBRARY={'modules/lib/math.tj','modules_nested/lib/base.tj','modules_nested/lib/middle.tj','modules_nested/lib/model.tj','namespaces/first.tj','namespaces/second.tj','namespaces/visibility_lib.tj'}
EXPECTED={'hello':'Hello from TJ!','uncaught_error':'unhandled failure','signup_validator':'Account created successfully!','btclient':'Usage:','tj-torrent':'Usage:','native_phase6_memory_test':'Compiler memory runtime: PASS checksum=','architecture_unified_backend_test':'true true'}
# Exact PASS marker is inferred only when the source itself prints a literal PASS marker.
def cmd(args,env,cwd,timeout,stdin=None):
    start=time.monotonic()
    try:
        p=subprocess.run([str(x) for x in args],cwd=cwd,env=env,input=stdin,stdin=subprocess.DEVNULL if stdin is None else None,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,timeout=timeout,errors='replace')
        return {'exit':p.returncode,'stdout':p.stdout[-10000:],'stderr':p.stderr[-10000:],'seconds':round(time.monotonic()-start,3)}
    except subprocess.TimeoutExpired as e:
        return {'exit':124,'stdout':str(e.stdout or '')[-10000:],'stderr':str(e.stderr or '')[-10000:],'seconds':round(time.monotonic()-start,3)}
    except OSError as e:return {'exit':125,'stdout':'','stderr':str(e),'seconds':round(time.monotonic()-start,3)}
def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('compilers',nargs=2,type=pathlib.Path);p.add_argument('--report-json',required=True,type=pathlib.Path);p.add_argument('--jobs',type=int,default=2);p.add_argument('--only',nargs='+',help='run named example stems only');p.add_argument('--opt',choices=['O0','O1','O2','O3','Os'],default='O0');p.add_argument('--build-timeout',type=int,default=120);p.add_argument('--run-timeout',type=int,default=20);a=p.parse_args()
    compilers=[c.resolve(strict=True) for c in a.compilers]; report=a.report_json.resolve(); report.parent.mkdir(parents=True,exist_ok=True)
    env={k:v for k,v in os.environ.items() if k == 'TJ_BUILD_SCRIPTS_ROOT' or not k.startswith('TJ_')};env.update(TJ_PATH=str(ROOT),TJ_COMPILER_WORKERS='1',TJ_GC_MODE='generational')
    entries=sorted((ROOT/'examples').rglob('*.tj')); entries=[s for s in entries if not a.only or s.stem in a.only]; rows=[]
    def save():
        counts={s:sum(r['status']==s for r in rows) for s in ['pass','fail','fixture-required','library']};report.write_text(json.dumps({'expected_sources':len(entries),'optimization':'-'+a.opt,'compilers':[str(c) for c in compilers],'counts':counts,'rows':sorted(rows,key=lambda r:r['source'])},indent=2)+'\n')
    def test(src):
        name=src.stem; rel=src.relative_to(ROOT/'examples').as_posix(); text=src.read_text(); row={'source':rel,'runs':[]}
        if rel in LIBRARY: row['status']='library';return row
        if name in FIXTURE:row['status']='fixture-required';return row
        if name.startswith('native_gui') and not (shutil.which('xvfb-run') or os.environ.get('DISPLAY')):row['status']='fixture-required';return row
        markers=re.findall(r'println\("([^"\n]*PASS[^"\n]*)"\)',text)
        with tempfile.TemporaryDirectory(prefix='tj-examples-') as td:
            d=pathlib.Path(td)
            for i,c in enumerate(compilers):
                w=d/str(i);w.mkdir();(w/'examples').symlink_to(ROOT/'examples',target_is_directory=True);(w/'tests').symlink_to(ROOT/'tests',target_is_directory=True)
                out=w/'program'; result={'compiler':i};row['runs'].append(result)
                settings=dict(env,TJ_COMPILER_INTERNALS='1') if name in ('architecture_retained_format_test','architecture_unified_backend_test') else env
                build=cmd([c,'build',src,'-'+a.opt,'-o',out],settings,ROOT,a.build_timeout);result['build']=build
                if build['exit']!=0:result['pass']=False;continue
                args=[]
                if name in FILE_ARGS:
                    path=w/'fixture';
                    if FILE_ARGS[name]=='directory':path.mkdir()
                    args=[path]
                stdin='Jane\nSmith\njane.smith@example.org\njane.smith@example.org\n12345\n' if name=='signup_validator' else None
                runargs=[out,*args]
                if name.startswith('native_gui') and shutil.which('xvfb-run'):runargs=['xvfb-run','-a',*runargs]
                run=cmd(runargs,settings,w,a.run_timeout,stdin);result['run']=run
                output=run['stdout']+'\n'+run['stderr']; wanted=EXPECTED.get(name);expected_exit=run['exit']!=0 and run['exit'] not in (124,125) if name in ('uncaught_error','btclient','tj-torrent') else run['exit']==0
                result['pass']=expected_exit and (not wanted or wanted in output) and (not markers or any(m in output for m in markers))
            row['status']='pass' if all(r['pass'] for r in row['runs']) else 'fail'
        return row
    # Start language examples first; large torrent imports later.
    entries.sort(key=lambda s:(s.stem.startswith('bt') or s.stem.startswith('tj-torrent'),s.name))
    with concurrent.futures.ThreadPoolExecutor(max_workers=a.jobs) as pool:
        for f in concurrent.futures.as_completed([pool.submit(test,s) for s in entries]):
            row=f.result();rows.append(row);save();print(row['status'],row['source'],flush=True)
    return int(any(r['status']=='fail' for r in rows))
if __name__=='__main__':raise SystemExit(main())
