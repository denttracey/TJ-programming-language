#!/usr/bin/env python3
"""Exercise the actual CLI: initial handshake racing, overlapping HTTP/TCP,
exclusive piece ownership, corrupt HTTP release/retry, and final integrity."""
import hashlib
import http.server
import os
from pathlib import Path
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time

PIECE=65536
COUNT=32
DATA=hashlib.shake_256(b'TJ hybrid transport regression').digest(PIECE*COUNT)
HASHES=b''.join(hashlib.sha1(DATA[i:i+PIECE]).digest() for i in range(0,len(DATA),PIECE))

def bencode(v):
    if isinstance(v,int):return b'i'+str(v).encode()+b'e'
    if isinstance(v,bytes):return str(len(v)).encode()+b':'+v
    if isinstance(v,list):return b'l'+b''.join(map(bencode,v))+b'e'
    return b'd'+b''.join(bencode(k)+bencode(v[k]) for k in sorted(v))+b'e'

def frame(tag,payload=b''):return struct.pack('>I',len(payload)+1)+bytes([tag])+payload

def exact(c,n):
    data=bytearray()
    while len(data)<n:
        part=c.recv(n-len(data))
        if not part:raise EOFError
        data.extend(part)
    return bytes(data)

class Fixture:
    def __init__(self,mode):
        self.mode=mode;self.lock=threading.Lock();self.started=threading.Event()
        self.http_active=0;self.http_peak=0;self.overlap=0
        self.http_requests=[];self.tcp_requests=[];self.handshakes={};self.errors=[]
        self.info={b'length':len(DATA),b'name':b'hybrid.iso',b'piece length':PIECE,b'pieces':HASHES,b'private':1}
        self.multi_files={}
        if mode in ('multi','multicorrupt'):
            split=24*PIECE+12345
            self.info.pop(b'length');self.info[b'name']=b'hybrid dir'
            self.info[b'files']=[{b'length':split,b'path':[b'one.bin']},{b'length':0,b'path':[b'empty']},{b'length':len(DATA)-split,b'path':[b'nested dir',b'two#.bin']}]
            self.multi_files={'/hybrid%20dir/one.bin':(0,split),'/hybrid%20dir/nested%20dir/two%23.bin':(split,len(DATA)-split)}
        self.infohash=hashlib.sha1(bencode(self.info)).digest()
        self.sockets=[];self.threads=[]
        for role in ('slow','fast'):
            ipv6=mode=='race6' and role=='fast'
            s=socket.socket(socket.AF_INET6 if ipv6 else socket.AF_INET,socket.SOCK_STREAM)
            s.bind(('::1' if ipv6 else '127.0.0.1',0));s.listen();s.settimeout(10)
            self.sockets.append(s)
            t=threading.Thread(target=self.peer,args=(s,role),daemon=True);t.start();self.threads.append(t)
        self.server=http.server.ThreadingHTTPServer(('127.0.0.1',0),Handler)
        self.server.fixture=self
        self.thread=threading.Thread(target=self.server.serve_forever,daemon=True);self.thread.start()
    def torrent(self):
        base=f'http://127.0.0.1:{self.server.server_port}'.encode()
        torrent={b'announce':base+b'/announce',b'info':self.info}
        if self.mode=='mixed':torrent[b'url-list']=[base+b'/good']
        elif self.mode=='corrupt':torrent[b'url-list']=[base+b'/bad',base+b'/good']
        elif self.mode=='multi':torrent[b'url-list']=[base+b'/good/']
        elif self.mode=='multicorrupt':torrent[b'url-list']=[base+b'/bad/',base+b'/good/']
        return bencode(torrent)
    def peer(self,s,role):
        try:
            c,_=s.accept()
            with c:
                c.settimeout(12);h=exact(c,68);assert h[28:48]==self.infohash
                with self.lock:self.handshakes[role]=time.monotonic()
                if role=='slow':
                    # Stall indefinitely; a real fast peer must not wait for us.
                    assert c.recv(1)==b''
                    return
                if self.mode in ('mixed','corrupt','multi','multicorrupt'):
                    # Ensure HTTP is actually serviced before the handshake is done.
                    assert self.started.wait(2.5),'HTTP was not started during pending handshake'
                reply=b'\x13BitTorrent protocol'+b'\0'*8+self.infohash+b'-TEST00-123456789012'
                assert len(reply)==68
                c.sendall(reply[:23]);time.sleep(.03);c.sendall(reply[23:])
                bitfield=b'\xff'*4 if self.mode not in ('mixed','multi') else b'\xff\xff\x00\x00'
                c.sendall(frame(5,bitfield)+frame(1))
                while True:
                    n=struct.unpack('>I',exact(c,4))[0];body=exact(c,n)
                    if body and body[0]==6:
                        piece,begin,size=struct.unpack('>III',body[1:]);assert 0<=piece<COUNT and 0<=begin<PIECE and 0<size<=16384 and begin+size<=PIECE
                        if self.mode in ('mixed','multi'):assert piece<COUNT//2
                        with self.lock:self.tcp_requests.append(piece)
                        time.sleep(.002)
                        at=piece*PIECE+begin;c.sendall(frame(7,struct.pack('>II',piece,begin)+DATA[at:at+size]))
                        with self.lock:
                            if self.http_active:self.overlap+=1
        except (EOFError,BrokenPipeError,ConnectionResetError):pass
        except Exception as e:self.errors.append((role,repr(e)))
        finally:s.close()
    def close(self):
        self.server.shutdown();self.server.server_close()
        for s in self.sockets:s.close()
        for t in self.threads:t.join(2)

class Handler(http.server.BaseHTTPRequestHandler):
    protocol_version='HTTP/1.1'
    def do_GET(self):
        f=self.server.fixture
        if self.path.startswith('/announce'):
            ipv4=b''.join(socket.inet_aton('127.0.0.1')+struct.pack('>H',s.getsockname()[1]) for s in f.sockets if s.family==socket.AF_INET)
            ipv6=b''.join(socket.inet_pton(socket.AF_INET6,'::1')+struct.pack('>H',s.getsockname()[1]) for s in f.sockets if s.family==socket.AF_INET6)
            response={b'interval':60,b'peers':ipv4}
            if ipv6:response[b'peers6']=ipv6
            body=bencode(response)
            self.send_response(200);self.send_header('Content-Length',str(len(body)));self.end_headers();self.wfile.write(body);return
        start,end=map(int,self.headers['Range'].removeprefix('bytes=').split('-'))
        path=self.path
        total=len(DATA)
        if f.multi_files:
            prefix, file_path=path.split('/',2)[1:]
            off,total=f.multi_files['/'+file_path]
            assert 0<=start<=end<total
            global_start,global_end=off+start,off+end
            assert global_start//PIECE==global_end//PIECE
            path='/'+prefix
        else:
            assert start%PIECE==0 and end==start+PIECE-1 and end<len(DATA)
            global_start,global_end=start,end
        piece=global_start//PIECE
        with f.lock:
            f.http_requests.append((path,piece));f.http_active+=1;f.http_peak=max(f.http_peak,f.http_active)
        f.started.set()
        try:
            time.sleep(.16 if path=='/good' else .22)
            body=DATA[global_start:global_end+1]
            if path=='/bad':body=bytes([body[0]^1])+body[1:]
            self.send_response(206);self.send_header('Content-Range',f'bytes {start}-{end}/{total}');self.send_header('Content-Length',str(len(body)));self.end_headers();self.wfile.write(body)
        except (BrokenPipeError,ConnectionResetError):pass
        finally:
            with f.lock:f.http_active-=1
    def log_message(self,*_):pass

def run(binary,mode):
    f=Fixture(mode)
    try:
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);torrent=root/'test.torrent';torrent.write_bytes(f.torrent());dest=root/'out.iso'
            env=dict(os.environ,TJ_REQUIRE_GC='1')
            r=subprocess.run([os.path.abspath(binary),'download',str(torrent),str(dest),'4000','2','0'],capture_output=True,text=True,timeout=30,env=env)
            assert r.returncode==0,(mode,r.returncode,r.stdout[-5000:],r.stderr)
            if f.multi_files:
                dest=dest/'hybrid dir'
                assert (dest/'one.bin').read_bytes()+(dest/'nested dir'/'two#.bin').read_bytes()==DATA,mode
                assert (dest/'empty').read_bytes()==b''
            else: assert dest.read_bytes()==DATA,mode
            for thread in f.threads:thread.join(2)
            assert not f.errors,f.errors
            assert set(f.handshakes)=={'slow','fast'},f.handshakes
            assert abs(f.handshakes['fast']-f.handshakes['slow'])<2.5,f.handshakes
            assert f.tcp_requests,mode
            if mode in ('mixed','multi'):
                assert f.http_requests and f.http_peak>=(1 if mode=='multi' else 2) and f.overlap>0,(f.http_requests,f.http_peak,f.overlap)
                assert not (set(f.tcp_requests)&{p for _,p in f.http_requests}),(f.tcp_requests,f.http_requests)
                assert 'Shared scheduler: completed with' in r.stdout,r.stdout[-5000:]
                assert 'Starting verified HTTP web seed fallback' not in r.stdout
            elif mode in ('corrupt','multicorrupt'):
                assert any(url=='/bad' for url,_ in f.http_requests),f.http_requests
                assert 'released unverified web-seed pieces for retry' in r.stdout,r.stdout[-5000:]
                assert 'Starting verified HTTP web seed fallback' not in r.stdout
                bad={p for url,p in f.http_requests if url=='/bad'}
                assert bad <= set(f.tcp_requests)|{p for url,p in f.http_requests if url=='/good'},(bad,f.tcp_requests,f.http_requests)
            print(f'{binary}: {mode}: exact file; handshake race; TCP pieces={len(set(f.tcp_requests))}, HTTP ranges={len(f.http_requests)}, overlapping TCP blocks={f.overlap}: PASS',flush=True)
    finally:f.close()

if __name__=='__main__':
    ipv6_available=False
    try:
        with socket.socket(socket.AF_INET6,socket.SOCK_STREAM) as probe:
            probe.bind(('::1',0));ipv6_available=True
    except OSError:print('IPv6 loopback unavailable: skipping IPv6 initial peer case')
    for binary in sys.argv[1:]:
        for mode in ('race','mixed','corrupt','multi','multicorrupt'):run(binary,mode)
        if ipv6_available:run(binary,'race6')
