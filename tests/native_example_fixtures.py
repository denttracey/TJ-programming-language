#!/usr/bin/env python3
"""Execute example cases needing actual network, file-descriptor or display fixtures.
Each test group has a separate bounded process and log. Never count missing groups as passes."""
import argparse, concurrent.futures, json, os, pathlib, signal, subprocess, sys, time
ROOT=pathlib.Path(__file__).resolve().parents[1]
NET={'connection':['bt_peer_connection_test'],'session':['bt_peer_session_test'],'event-order':['bt_peer_event_order_test'],'async-event':['bt_async_event_loop_test'],'handshake':['bt_handshake_fairness_test'],'poll':['bt_poll_fairness_test'],'nonblocking':['bt_nonblocking_transport_test'],'block-download':['bt_download_peer_test'],'async-http':['bt_http_async_batch_test'],'tracker-timeout':['bt_tracker_timeout_test'],'dual-stack':['bt_dual_stack_test'],'trackers':['bt_udp_tracker_test','bt_http_tracker_test','bt_dht_test'],'https':['bt_https_tracker_test'],'cache':['bt_dht_cache_test'],'routing':['bt_dht_routing_test'],'maintenance':['bt_dht_maintenance_test'],'managed':['bt_net_managed_test'],'native-io':['native_binary_io_test']}
def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('compilers',nargs=2,type=pathlib.Path);p.add_argument('--report-json',type=pathlib.Path,required=True);p.add_argument('--jobs',type=int,default=2);p.add_argument('--timeout',type=int,default=300);p.add_argument('--only',nargs='+');a=p.parse_args()
    cs=[str(c.resolve(strict=True)) for c in a.compilers];out=a.report_json.resolve();logs=out.parent/(out.stem+'-logs');logs.mkdir(parents=True,exist_ok=True)
    env={k:v for k,v in os.environ.items() if k == 'TJ_BUILD_SCRIPTS_ROOT' or not k.startswith('TJ_')};env.update(TJ_PATH=str(ROOT),TJ_COMPILER_WORKERS='1',TJ_REGRESSION_COMPILER0=cs[0],TJ_REGRESSION_COMPILER2=cs[1],TJ_COMPILE_TIMEOUT='120',TJ_GC_MODE='generational')
    groups={f'net-{k}':(['sh','scripts/test/test-network-regression.sh',k],v) for k,v in NET.items()}
    groups.update({'web':(['python3','tests/native_web.py',*cs],['phase_i_tcp_test','phase_i_http_client','tj-web-demo']), 'web-tls':(['python3','tests/native_web_extended.py',*cs],['phase_i_tls_client']), 'web-hardening':(['python3','tests/native_web_hardening.py',*cs],['phase_i_dns_test','phase_i_tls_context_test']), 'gui':(['python3','tests/native_gui.py',*cs],['native_gui_events','native_gui_multi_events']), 'gui-bench':(['python3','bench/native_gui_bench.py','--updates','100','--repetitions','1',*cs],['native_gui_bench']), 'torrent-gui':(['python3','tests/native_torrent_gui.py',*cs],['tj-torrent-native-gui']), 'reactor':(['sh','scripts/test/test-native-reactor.sh',*cs],['native_reactor_test']), 'coordination':(['sh','scripts/test/test-native-runtime-coordination.sh',*cs],['native_blocking_socket_test']), 'lightweight':(['sh','scripts/test/test-native-lightweight.sh',*cs],['native_poll_many_ready_test'])})
    # Native GUI interactive demos are intentionally not represented as a
    # complete behavioral pass without an explicit event sequence.
    if a.only:
        unknown=set(a.only)-groups.keys()
        if unknown:p.error(f'unknown groups: {sorted(unknown)}')
        groups={k:groups[k] for k in a.only}
    results=[]
    def run(item):
        name,(cmd,cases)=item;start=time.monotonic();log=logs/(name+'.log')
        with log.open('wb') as f:
            with subprocess.Popen(cmd,cwd=ROOT,env=env,stdout=f,stderr=subprocess.STDOUT,start_new_session=True) as child:
                try:rc=child.wait(timeout=a.timeout)
                except subprocess.TimeoutExpired:
                    os.killpg(child.pid,signal.SIGKILL);child.wait();rc=124
        return {'group':name,'examples':cases,'exit':rc,'status':'pass' if rc==0 else 'fail','seconds':round(time.monotonic()-start,3),'log':str(log.relative_to(out.parent))}
    def save():out.write_text(json.dumps({'groups_expected':len(groups),'compilers':cs,'results':sorted(results,key=lambda r:r['group'])},indent=2)+'\n')
    with concurrent.futures.ThreadPoolExecutor(max_workers=a.jobs) as pool:
        for fut in concurrent.futures.as_completed([pool.submit(run,item) for item in groups.items()]):
            result=fut.result();results.append(result);save();print(result['status'],result['group'],result['seconds'],flush=True)
    return int(any(r['exit'] for r in results))
if __name__=='__main__':raise SystemExit(main())
