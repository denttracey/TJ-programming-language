#!/usr/bin/env python3
"""Stream a deterministic large payload from a local range server. The fixture
never retains the whole ISO in RAM. No public network access is required."""
import argparse
import hashlib
import http.server
import os
from pathlib import Path
import struct
import subprocess
import tempfile
import threading
import time

from bittorrent_hybrid_integration import bencode
from bittorrent_multipiece_integration import sample_rss_kib

PIECE=262144

def payload(piece,length):
    return hashlib.shake_256(b'TJ large async HTTP fixture'+struct.pack('>Q',piece)).digest(length)

class Server(http.server.ThreadingHTTPServer):
    request_queue_size=32

class Seed(http.server.BaseHTTPRequestHandler):
    protocol_version='HTTP/1.1'
    def do_GET(self):
        s=self.server
        if self.path.startswith('/announce'):
            data=bencode({b'interval':60,b'peers':b''});status=200
        else:
            start,end=map(int,self.headers['Range'].removeprefix('bytes=').split('-'))
            if start<0 or start%PIECE or end!=min(start+PIECE,s.total)-1:
                self.send_error(416);return
            with s.lock:
                s.requests.append(start//PIECE);s.active+=1;s.peak=max(s.peak,s.active)
            try:
                time.sleep(.015)
                data=payload(start//PIECE,end-start+1)
                self.send_response(206);self.send_header('Content-Range',f'bytes {start}-{end}/{s.total}')
                self.send_header('Content-Length',str(len(data)));self.end_headers();self.wfile.write(data)
            finally:
                with s.lock:s.active-=1
            return
        self.send_response(status);self.send_header('Content-Length',str(len(data)));self.end_headers();self.wfile.write(data)
    def log_message(self,*_):pass

def run(binary,total,hashes,expected):
    with Server(('127.0.0.1',0),Seed) as server,tempfile.TemporaryDirectory() as td:
        server.total=total;server.requests=[];server.lock=threading.Lock();server.active=server.peak=0
        threading.Thread(target=server.serve_forever,daemon=True).start()
        try:
            root=Path(td);torrent=root/'large.torrent';dest=root/'large.iso';log=root/'client.log'
            base=f'http://127.0.0.1:{server.server_port}'.encode()
            torrent.write_bytes(bencode({b'announce':base+b'/announce',b'url-list':[base+b'/seed'],b'info':{b'length':total,b'name':b'large.iso',b'piece length':PIECE,b'pieces':hashes,b'private':1}}))
            start=time.monotonic();peak=0
            with log.open('w') as f:
                p=subprocess.Popen([os.path.abspath(binary),'download',str(torrent),str(dest),'1000','8','0'],stdout=f,stderr=subprocess.STDOUT,env=dict(os.environ,TJ_REQUIRE_GC='1'))
                try:
                    while p.poll() is None:
                        if time.monotonic()-start>240:raise TimeoutError('large web-seed test timed out')
                        peak=max(peak,sample_rss_kib(p.pid));time.sleep(.05)
                finally:
                    if p.poll() is None:p.kill();p.wait()
            elapsed=time.monotonic()-start
            assert p.returncode==0,log.read_text()[-5000:]
            actual=hashlib.sha256()
            with dest.open('rb') as f:
                while True:
                    data=f.read(1024*1024)
                    if not data:break
                    actual.update(data)
            assert dest.stat().st_size==total and actual.hexdigest()==expected
            count=(total+PIECE-1)//PIECE
            assert sorted(server.requests)==list(range(count)),(len(server.requests),count)
            assert server.peak>=2,server.peak
            assert peak==0 or peak<256*1024,f'peak RSS exceeded 256 MiB: {peak/1024:.1f} MiB'
            print(f'{binary}: {total/1048576:.1f} MiB, {count} verified pieces, {elapsed:.2f}s, peak RSS {peak/1024:.1f} MiB, SHA-256 exact: PASS',flush=True)
        finally:server.shutdown()

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--mib',type=int,default=128);parser.add_argument('clients',nargs='+');args=parser.parse_args()
    if args.mib<1 or args.mib>4096:parser.error('--mib must be 1..4096')
    total=args.mib*1048576;hashes=[];expected=hashlib.sha256()
    for start in range(0,total,PIECE):
        data=payload(start//PIECE,min(PIECE,total-start));hashes.append(hashlib.sha1(data).digest());expected.update(data)
    for binary in args.clients:run(binary,total,b''.join(hashes),expected.hexdigest())
