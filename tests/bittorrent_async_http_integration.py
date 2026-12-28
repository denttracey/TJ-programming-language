#!/usr/bin/env python3
"""Native asynchronous HTTP batch lifecycle under forced TJ GC."""
import hashlib
import http.server
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time

DATA = hashlib.shake_256(b'TJ async HTTP batch regression').digest(262144)
PIECE = 65536
HASHES = ''.join(hashlib.sha1(DATA[i:i+PIECE]).hexdigest() for i in range(0,len(DATA),PIECE))

class CancellationServer(http.server.ThreadingHTTPServer):
    def handle_error(self, request, client_address):
        if not isinstance(sys.exc_info()[1], (BrokenPipeError, ConnectionResetError)):
            super().handle_error(request, client_address)

class Seed(http.server.BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'
    def do_GET(self):
        start,end=map(int,self.headers['Range'].removeprefix('bytes=').split('-'))
        assert 0<=start<=end<len(DATA)
        with self.server.lock:
            self.server.requests.append(self.path)
            self.server.inflight+=1
            self.server.peak=max(self.server.peak,self.server.inflight)
        try:
            time.sleep(.65 if self.path=='/slow' else .08)
            body=DATA[start:end+1]
            self.send_response(206)
            self.send_header('Content-Range',f'bytes {start}-{end}/{len(DATA)}')
            self.send_header('Content-Length',str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        except (BrokenPipeError,ConnectionResetError): pass
        finally:
            with self.server.lock:self.server.inflight-=1
    def log_message(self,*_):pass

for binary in sys.argv[1:]:
    with CancellationServer(('127.0.0.1',0),Seed) as server, tempfile.TemporaryDirectory() as d:
        server.lock=threading.Lock();server.requests=[];server.inflight=server.peak=0
        threading.Thread(target=server.serve_forever,daemon=True).start()
        try:
            dest=Path(d)/'out.iso'
            r=subprocess.run([os.path.abspath(binary),f'http://127.0.0.1:{server.server_port}',str(dest),HASHES,hashlib.sha1(DATA).hexdigest()],capture_output=True,text=True,timeout=15,env=dict(os.environ,TJ_REQUIRE_GC='1',TJ_GC_STRESS_EVERY='1'))
            assert r.returncode==0,(r.returncode,r.stdout,r.stderr)
            assert dest.read_bytes()==DATA
            assert '/slow' in server.requests and server.requests.count('/fast')==4,server.requests
            assert server.peak>=2,server.peak
            print(binary+': '+r.stdout.strip(),flush=True)
        finally:server.shutdown()
