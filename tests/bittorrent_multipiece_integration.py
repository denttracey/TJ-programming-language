#!/usr/bin/env python3
"""Real TCP tracker/peer regression: 384 x 64 KiB pieces, two seeders, resume.
Uses synthetic payload, no internet access. Asserts byte equality, early piece
completion, bounded Linux/macOS RSS, and rehash-on-restart.
"""
import hashlib
import http.server
import os
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

PIECE = 65536
COUNT = 384
DATA = hashlib.shake_256(b'TJ multipiece regression v1').digest(PIECE * COUNT)
HASHES = b''.join(hashlib.sha1(DATA[i:i+PIECE]).digest() for i in range(0, len(DATA), PIECE))

def bstr(b): return str(len(b)).encode() + b':' + b
INFO = b'd6:lengthi' + str(len(DATA)).encode() + b'e4:name9:multi.iso12:piece lengthi65536e6:pieces' + bstr(HASHES) + b'7:privatei1ee'
HASH = hashlib.sha1(INFO).digest()
def frame(id, payload=b''):
    return struct.pack('>I', len(payload)+1) + bytes([id]) + payload

def exact(conn,n):
    out = bytearray()
    while len(out)<n:
        part=conn.recv(n-len(out))
        if not part: raise EOFError
        out.extend(part)
    return bytes(out)

class Peer:
    def __init__(self, id):
        self.sock=socket.socket(); self.sock.bind(('127.0.0.1',0)); self.sock.listen(2)
        self.port=self.sock.getsockname()[1]; self.id=id; self.requests=[]; self.error=None
        self.thread=threading.Thread(target=self.run,daemon=True); self.thread.start()
    def run(self):
        try:
            self.sock.settimeout(15)
            conn,_=self.sock.accept()
            with conn:
                conn.settimeout(90)
                hs=exact(conn,68)
                assert hs[28:48]==HASH
                conn.sendall(b'\x13BitTorrent protocol'+b'\0'*8+HASH+('-TST%03d-123456789012'%self.id).encode())
                conn.sendall(frame(5,b'\xff'*(COUNT//8))+frame(1))
                while True:
                    n=struct.unpack('>I',exact(conn,4))[0]
                    body=exact(conn,n)
                    if body and body[0]==6:
                        piece,begin,size=struct.unpack('>III',body[1:])
                        assert 0<=piece<COUNT and 0<=begin<PIECE and 0<size<=16384 and begin+size<=PIECE
                        self.requests.append((piece,begin,size))
                        at=piece*PIECE+begin
                        msg=frame(7,struct.pack('>II',piece,begin)+DATA[at:at+size])
                        # Split the header and part of the body on some requests.
                        if len(self.requests)%17==0:
                            conn.sendall(msg[:7]);conn.sendall(msg[7:])
                        else: conn.sendall(msg)
        except (EOFError,ConnectionResetError,BrokenPipeError): pass
        except Exception as e: self.error=e
        finally: self.sock.close()

class Tracker(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        compact=b''.join(socket.inet_aton('127.0.0.1')+struct.pack('>H',p.port) for p in self.server.peers)
        body=b'd8:intervali60e5:peers'+bstr(compact)+b'e'
        self.send_response(200);self.send_header('Content-Length',str(len(body)));self.end_headers();self.wfile.write(body)
    def log_message(self,*_):pass

def sample_rss_kib(pid):
    # Linux reports a high-water mark. Darwin ps reports current resident
    # bytes in KiB, so record the largest observed sample throughout the run.
    if sys.platform.startswith('linux'):
        try:
            for line in Path(f'/proc/{pid}/status').read_text().splitlines():
                if line.startswith('VmHWM:'): return int(line.split()[1])
        except (OSError, ValueError): pass
    elif sys.platform == 'darwin':
        try:
            text=subprocess.check_output(['ps','-o','rss=','-p',str(pid)],stderr=subprocess.DEVNULL,text=True)
            return int(text.strip())
        except (OSError, ValueError, subprocess.CalledProcessError): pass
    return 0

def run_client(binary,torrent,dest,log):
    start=time.monotonic(); peak=0
    env=dict(os.environ)
    env.setdefault('TJ_REQUIRE_GC','1')
    with log.open('w+') as f:
        p=subprocess.Popen([binary,'download',str(torrent),str(dest),'2000','8','0'],stdout=f,stderr=subprocess.STDOUT,env=env)
        try:
            while p.poll() is None:
                if time.monotonic()-start>120: raise TimeoutError('multi-piece download timed out')
                peak=max(peak,sample_rss_kib(p.pid))
                time.sleep(.05)
        finally:
            if p.poll() is None:p.kill();p.wait()
    text=log.read_text()
    assert p.returncode==0, text[-10000:]
    assert dest.read_bytes()==DATA,'output differs from expected binary payload'
    if sys.platform in ('linux','darwin') and time.monotonic()-start >= .1:
        assert peak>0, 'RSS measurement unavailable on a supported platform'
    assert peak==0 or peak<256*1024, f'peak RSS too high: {peak/1024:.1f} MiB'
    return text,peak,time.monotonic()-start

def run(binary):
    with tempfile.TemporaryDirectory(prefix='tj-multipiece-') as d:
        root=Path(d); dest=root/'out.iso'; torrent=root/'test.torrent'; log=root/'log'
        server=http.server.HTTPServer(('127.0.0.1',0),Tracker)
        server.peers=[Peer(0),Peer(1)]
        threading.Thread(target=server.serve_forever,daemon=True).start()
        torrent.write_bytes(b'd8:announce'+bstr(f'http://127.0.0.1:{server.server_port}/announce'.encode())+b'4:info'+INFO+b'e')
        try:
            text,peak,elapsed=run_client(binary,torrent,dest,log)
            # Ensure early completed pieces, not merely data arriving until EOF.
            import re
            progress=re.findall(r'Downloaded (\d+)/\d+ bytes; (\d+) verified pieces',text)
            assert any(0<int(n)<COUNT for _,n in progress),text[-3000:]
            for peer in server.peers:
                peer.thread.join(2)
                assert not peer.error,peer.error
            print(f'{binary}: 24 MiB, 384 verified pieces, {elapsed:.2f}s, peak RSS {peak/1024:.1f} MiB: PASS',flush=True)
            # Complete existing file must resume without a network connection.
            text,_,_=run_client(binary,torrent,dest,log)
            assert 'Announcing to tracker' not in text,text
            # Corrupt one disk piece: only that piece should be fetched again.
            with dest.open('r+b') as f:
                f.seek(101*PIECE+13);f.write(b'\0'*64)
            server.peers=[Peer(2),Peer(3)]
            text,_,_=run_client(binary,torrent,dest,log)
            for peer in server.peers: peer.thread.join(2)
            requests=[r for peer in server.peers for r in peer.requests]
            assert requests and {r[0] for r in requests}=={101},requests[:20]
            print(f'{binary}: existing-file rehash + corrupt piece repair: PASS',flush=True)
        finally: server.shutdown();server.server_close()

if __name__=='__main__':
    if len(sys.argv)<2: raise SystemExit('usage: bittorrent_multipiece_integration.py CLIENT [CLIENT ...]')
    for binary in sys.argv[1:]:run(os.path.abspath(binary))
