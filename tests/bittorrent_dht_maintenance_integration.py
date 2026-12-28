#!/usr/bin/env python3
"""Real UDP probes against a full bucket, an offline member, and a stale bucket."""
import os, socket, struct, subprocess, sys, tempfile, threading, time
from pathlib import Path
from bittorrent_hybrid_integration import bencode

LOCAL=b'\x01'+bytes(19)
IDS=[b'\x80'+i.to_bytes(19,'big') for i in range(1,10)]+[b'\x40'+bytes(19)]

def run(binary):
    sockets=[];threads=[];errors=[];stop=threading.Event();received=[[] for _ in IDS];now=int(time.time())
    try:
        for _ in IDS:
            s=socket.socket(socket.AF_INET,socket.SOCK_DGRAM);s.bind(('127.0.0.1',0));s.settimeout(.1);sockets.append(s)
        def endpoint(i):return socket.inet_aton('127.0.0.1')+struct.pack('!H',sockets[i].getsockname()[1])
        def record(i,stamp):return struct.pack('!I',stamp)+IDS[i]+endpoint(i)
        def serve(i,s):
            while not stop.is_set():
                try:msg,addr=s.recvfrom(4096)
                except socket.timeout:continue
                except OSError:return
                try:
                    kind='ping' if b'4:ping' in msg else 'refresh' if b'9:find_node' in msg else 'lookup'
                    received[i].append(kind)
                    if i==0:continue
                    tx=msg.split(b'1:t2:',1)[1][:2]
                    if kind=='refresh':
                        target=msg.split(b'6:target20:',1)[1][:20]
                        assert (int.from_bytes(target,'big')^int.from_bytes(LOCAL,'big')).bit_length()-1==158
                    s.sendto(bencode({b't':tx,b'y':b'r',b'r':{b'id':IDS[i]}}),addr)
                except Exception as e:errors.append(repr(e))
        for i,s in enumerate(sockets):
            t=threading.Thread(target=serve,args=(i,s),daemon=True);t.start();threads.append(t)
        with tempfile.TemporaryDirectory() as td:
            cache=Path(td)/'dht';Path(str(cache)+'.node-id').write_bytes(LOCAL)
            Path(str(cache)+'.routes4.v2').write_bytes(record(0,now-1800)+b''.join(record(i,now-5) for i in range(1,8))+record(9,now-1800))
            Path(str(cache)+'.replacements4.v2').write_bytes(record(8,now-10))
            env=dict(os.environ,TJ_REQUIRE_GC='1',TJ_GC_STRESS_EVERY='127',TJ_DHT_ROUTERS=f'127.0.0.1:{sockets[8].getsockname()[1]}',TJ_DHT_IDENTITY=str(cache)+'.node-id')
            r=subprocess.run([os.path.abspath(binary),str(cache)],env=env,capture_output=True,text=True,timeout=25)
            assert r.returncode==0 and 'PASS' in r.stdout,(r.returncode,r.stdout,r.stderr[-2000:],received,errors)
            routes=Path(str(cache)+'.routes4.v2').read_bytes();ids=[routes[i+4:i+24] for i in range(0,len(routes),30)]
            assert len(ids)==9 and IDS[0] not in ids and set(ids)==set(IDS[1:]),ids
            assert received[0].count('ping')==2 and 'refresh' in received[9] and not errors,(received,errors)
            assert Path(str(cache)+'.replacements4.v2').read_bytes()==b''
            print(binary+': '+r.stdout.strip().splitlines()[-1],flush=True)
    finally:
        stop.set()
        for s in sockets:s.close()
        for t in threads:t.join(1)

if __name__=='__main__':
    for binary in sys.argv[1:]:run(binary)
