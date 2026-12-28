#!/usr/bin/env python3
"""Verify repaired library sources and retest the four failing network groups."""
import hashlib, json, os, re, socket, subprocess, sys, tempfile, threading
from pathlib import Path
root=Path(__file__).resolve().parents[2]
cs=[Path(x).resolve() for x in sys.argv[1:]]
if len(cs)!=2 or not all(os.access(x,os.X_OK) for x in cs):
    sys.exit('Usage: network-random-retest.py STAGE0 STAGE2')
os.chdir(root)
(root/'verification').mkdir(exist_ok=True)
out=Path(tempfile.mkdtemp(prefix='network-random-retest-',dir=root/'verification'))
print('Evidence directory:',out,flush=True)
env={k:v for k,v in os.environ.items() if not k.startswith('TJ_')}
env.update(TJ_PATH=str(root),TJ_CACHE_DIR=str(out/'fresh-cache'),TJ_COMPILER_BACKEND='strict',TJ_COMPILER_WORKERS='1',TJ_NATIVE_LTO='0')
def sha(p): return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def run(args,timeout=300,extra=None):
    args=list(map(str,args)); print('+',' '.join(args),flush=True)
    p=subprocess.run(args,env=dict(env,**(extra or {})),cwd=root,timeout=timeout,text=True,capture_output=True)
    print(p.stdout+p.stderr,end='',flush=True); p.check_returncode(); return p.stdout
for name,h in {'lib/bt_discovery.tj':'fe7955bc03bce6720bd2f71e9a437db5ca8b3abe5b24e48b02c06fddd771f64a','lib/bt_tracker_async.tj':'2d5de91a28cd2830a99d1c2d38470e4aa389c6e423f96047ba4aff083da127da'}.items():
    actual=sha(name); print(name,actual,flush=True)
    if actual!=h: sys.exit('Wrong library revision: extract correction in tj-src')
run([sys.executable,'scripts/bootstrap/amalgamate-runtime.py','--check'])
print('Runtime SHA256:',sha('runtime/tj_runtime.c'),flush=True)
run(['clang','--version'])
def build(c,src,label,required):
    ir=out/(label+'.ll'); binary=out/label
    run([c,'emit-ir',src,'-O3','-o',ir]); print('IR SHA256:',sha(ir),flush=True)
    text=ir.read_text()
    for name,n in required.items():
        m=re.search(r'^define\b[^\n]*@tj_fn_'+re.escape(name)+r'\([^\n]*\{\n(.*?)^}',text,re.M|re.S)
        count=len(re.findall(r'\bcall\b[^\n]*@tj_secure_random\(',m.group(1))) if m else -1
        if count!=n: raise RuntimeError(f'{name}: expected {n} secureRandom calls, got {count}; source provenance failure')
        print(f'{label}: {name}: {count} secureRandom calls PASS',flush=True)
    run(['sh','dist/scripts/link-native.sh','runtime/tj_runtime.c',ir,binary,'-O3']); return binary

def echo(binary):
    for family,host,prefix in [(socket.AF_INET,'127.0.0.1','4:'),(socket.AF_INET6,'::1','6:')]:
        for gc in ('full','generational'):
            packets=[]; errors=[]
            with socket.socket(family,socket.SOCK_DGRAM) as sock:
                sock.bind((host,0));sock.settimeout(7)
                def serve():
                    try:
                        msg,addr=sock.recvfrom(256);packets.append(len(msg))
                        if len(msg)!=8 or msg[:2]!=b'\xab\xcd': raise ValueError('unexpected probe packet')
                        sock.sendto(msg,addr)
                    except Exception as e: errors.append(repr(e))
                t=threading.Thread(target=serve,daemon=True);t.start()
                try: result=run([binary,prefix+host,sock.getsockname()[1]],12,{'TJ_GC_MODE':gc,'TJ_GC_STRESS_EVERY':'127','TJ_REQUIRE_GC':'1'})
                finally:
                    t.join(8); print('UDP probe:',host,gc,'packet lengths:',packets,'errors:',errors,flush=True)
                if packets!=[8] or errors or 'PASS' not in result: raise RuntimeError('UDP echo failed')
base={'btDhtNodeId':1,'btDhtStartJob':1,'btDhtMaintenance':1}
cases=[('cache','bt_dht_cache_test','bittorrent_dht_cache_integration.py',base),('routing','bt_dht_routing_test','bittorrent_dht_routing_integration.py',base),('maintenance','bt_dht_maintenance_test','bittorrent_dht_maintenance_integration.py',base),('discovery-pex','tj-torrent','bittorrent_discovery_pex_integration.py',dict(base,btTrackerUdpConnect=2))]
status={}
def gate(label,fn):
    try: fn();status[label]='PASS'
    except Exception as e: status[label]='FAIL';print(repr(e),flush=True)
    print('GATE',status[label]+':',label,flush=True)
    (out/'status.json').write_text(json.dumps(status,indent=2)+'\n')
for i,c in enumerate(cs):
    gate(f'{i}-random-udp',lambda:echo(build(c,'tests/native_random_udp_probe.tj',f'{i}-random-udp',{})))
    for label,src,fixture,required in cases:
        def test():
            b=build(c,f'examples/{src}.tj',f'{i}-{label}',required)
            run([sys.executable,'tests/'+fixture,b],180)
        gate(f'{i}-{label}',test)
print(json.dumps(status,indent=2),flush=True)
print('Evidence directory:',out,flush=True)
sys.exit(0 if all(v=='PASS' for v in status.values()) else 1)
