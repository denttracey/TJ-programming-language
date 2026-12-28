#!/usr/bin/env python3
"""Real wire fixtures for source-port-bound UDP tracker, PEX and async DHT."""
import hashlib, http.server, os, select, socket, struct, subprocess, sys, tempfile, threading, time
from pathlib import Path
from bittorrent_hybrid_integration import bencode, exact, frame

DATA = hashlib.shake_256(b'TJ discovery fixture').digest(8*65536)
PIECE=65536

def compact(port, ipv6=False): return socket.inet_pton(socket.AF_INET6 if ipv6 else socket.AF_INET, '::1' if ipv6 else '127.0.0.1')+struct.pack('!H',port)
def listener(ipv6=False):
    s=socket.socket(socket.AF_INET6 if ipv6 else socket.AF_INET);s.bind(('::1' if ipv6 else '127.0.0.1',0));s.listen();s.settimeout(10);return s

def run(binary, mode):
    private=mode=='private'; pex=mode in ('pex','pex6'); dht=mode=='dht'; ipv6=mode=='udp6'; pex6=mode=='pex6'
    info={b'name':b'fixture.iso',b'length':len(DATA),b'piece length':PIECE,b'pieces':b''.join(hashlib.sha1(DATA[i:i+PIECE]).digest() for i in range(0,len(DATA),PIECE))}
    if private:info[b'private']=1
    ih=hashlib.sha1(bencode(info)).digest(); errors=[]; messages=[]; completed=threading.Event(); slow_started=threading.Event(); slow_finished=threading.Event(); dht_started=threading.Event(); udp_ok=threading.Event(); source_seen=threading.Event(); advertised=threading.Event(); threads=[]
    with listener(ipv6) as first, listener(pex6) as second, socket.socket(socket.AF_INET6 if ipv6 else socket.AF_INET,socket.SOCK_DGRAM) as udp, socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as router, tempfile.TemporaryDirectory() as td:
        udp.bind(('::1' if ipv6 else '127.0.0.1',0));udp.settimeout(10);router.bind(('127.0.0.1',0));router.settimeout(10)
        p1=first.getsockname()[1];p2=second.getsockname()[1]
        def spawn(fn):
            def wrapped():
                try:fn()
                except (EOFError,BrokenPipeError,ConnectionResetError):pass
                except Exception as exc:errors.append(repr(exc))
            t=threading.Thread(target=wrapped,daemon=True);t.start();threads.append(t)
        def tracker():
            data,addr=udp.recvfrom(1024);assert len(data)==16 and data[:12]==bytes.fromhex('000004172710198000000000')
            token=b'\x91\x82\x73\x64\x55\x46\x37\x28';udp.sendto(b'\0'*4+bytes(x^255 for x in data[12:16])+token,addr);udp.sendto(b'\0'*4+data[12:16]+token,addr)
            msg,addr2=udp.recvfrom(1024);assert addr==addr2,('UDP source port changed',addr,addr2)
            assert len(msg)==98 and msg[:8]==token and msg[8:12]==b'\0\0\0\1' and msg[16:36]==ih
            udp.sendto(struct.pack('!I',1)+bytes(x^255 for x in msg[12:16])+struct.pack('!III',60,0,1)+compact(p1,ipv6),addr);udp.sendto(struct.pack('!I',1)+msg[12:16]+struct.pack('!III',60,0,1)+compact(p1,ipv6),addr);udp_ok.set()
        def dht_server():
            msg,addr=router.recvfrom(4096);assert b'9:get_peers' in msg and ih in msg
            assert slow_started.is_set() and not slow_finished.is_set(),'DHT did not overlap slow tracker'
            dht_started.set();tx=msg.split(b'1:t2:',1)[1][:2]
            router.sendto(bencode({b't':tx,b'y':b'r',b'r':{b'id':b'R'*20,b'values':[compact(p1)]}}),addr)
        class Slow(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                slow_started.set();completed.wait(6);slow_finished.set()
                body=bencode({b'interval':60,b'peers':b''})
                try:self.send_response(200);self.send_header('Content-Length',str(len(body)));self.end_headers();self.wfile.write(body)
                except (BrokenPipeError,ConnectionResetError):pass
            def log_message(self,*_):pass
        def peer(s, relay):
            c,_=s.accept()
            with c:
                c.settimeout(10);h=exact(c,68);assert h[28:48]==ih
                if not relay:source_seen.set()
                reserved=bytearray(8);reserved[5]=16
                c.sendall(b'\x13BitTorrent protocol'+reserved+ih+b'-TEST00-123456789012')
                if relay:
                    c.sendall(frame(5,b'\0')+frame(20,b'\0'+bencode({b'm':{b'ut_pex':7}})))
                    c.sendall(frame(20,b'\1'+bencode({(b'added6' if pex6 else b'added'):compact(p2,pex6),(b'added6.f' if pex6 else b'added.f'):b'\0'})))
                else:
                    c.sendall(frame(5,b'\xff')+frame(1)+frame(20,b'\0'+bencode({b'm':{b'ut_pex':7}})))
                    if private:c.sendall(frame(20,b'\1'+bencode({b'added':compact(p2),b'added.f':b'\0'})))
                while True:
                    n=struct.unpack('!I',exact(c,4))[0];body=exact(c,n)
                    if not body:continue
                    if body[0]==20:
                        messages.append((relay,body[1],body[2:]))
                        if relay and body[1]==7 and compact(p2,pex6) in body[2:]:advertised.set()
                        assert not private,'PEX advertised on private torrent'
                    if body[0]==6:
                        assert not relay
                        i,offset,size=struct.unpack('!III',body[1:]);start=i*PIECE+offset
                        time.sleep(.025);c.sendall(frame(7,struct.pack('!II',i,offset)+DATA[start:start+size]))
        with http.server.ThreadingHTTPServer(('127.0.0.1',0),Slow) as server:
            spawn(server.serve_forever)
            if dht:spawn(dht_server)
            else:spawn(tracker)
            spawn(lambda:peer(first,pex))
            if pex:spawn(lambda:peer(second,False))
            base=f'http://127.0.0.1:{server.server_port}/announce'.encode();u=f'udp://{"[::1]" if ipv6 else "127.0.0.1"}:{udp.getsockname()[1]}/announce'.encode()
            meta={b'announce':base if dht else u,b'info':info}
            if not dht and not private:meta[b'announce-list']=[[base],[u]]
            root=Path(td);torrent=root/'fixture.torrent';dest=root/'fixture.iso';torrent.write_bytes(bencode(meta))
            env=dict(os.environ,TJ_REQUIRE_GC='1',TJ_GC_STRESS_EVERY='127',TJ_DHT_CACHE=str(root/'dht'),TJ_DHT_ROUTERS=f'127.0.0.1:{router.getsockname()[1]}',TJ_DISABLE_DHT='0' if dht else '1')
            try:
                r=subprocess.run([os.path.abspath(binary),'download',str(torrent),str(dest),'1500','4','0'],env=env,capture_output=True,text=True,timeout=25)
                assert r.returncode==0 and dest.read_bytes()==DATA,(r.returncode,r.stdout[-5000:],r.stderr[-2000:])
                if not private:assert not slow_finished.is_set(),'download waited for slow tracker'
                if dht:assert dht_started.is_set()
                else:assert udp_ok.is_set()
                if pex:assert source_seen.is_set() and advertised.is_set() and any(relay and eid==0 and b'ut_pex' in body for relay,eid,body in messages),messages
                if private:assert not messages and not select.select([second],[],[],0)[0], 'private PEX accepted'
                assert not errors,errors
                print(f'{binary}: {mode}: exact file, '+('same UDP socket, incoming/outgoing PEX, slow HTTP overlap' if pex else 'DHT/HTTP overlap' if dht else 'same UDP socket, IPv6 tracker' if ipv6 else 'same UDP socket, private PEX disabled')+': PASS',flush=True)
            finally:completed.set();server.shutdown()

if __name__=='__main__':
    for binary in sys.argv[1:]:
        for mode in ('pex','pex6','dht','private','udp6'):run(binary,mode)
