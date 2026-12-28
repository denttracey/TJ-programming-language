#!/usr/bin/env python3
"""Controlled loopback qualification for the concurrent Phase I server.
Python/openssl are test tools, never application dependencies.
"""
import os, socket, ssl, subprocess, sys, tempfile, threading, time, selectors
from pathlib import Path
from native_web import ENV, run, build, read_response
ROOT=Path(__file__).resolve().parents[1]
if os.environ.get('TJ_TLS_LIBRARY'): ENV['TJ_TLS_LIBRARY']=os.environ['TJ_TLS_LIBRARY']

class Server:
    def __init__(self, exe, *args, env=ENV):
        self.p=subprocess.Popen([str(exe),'0',*map(str,args)],stdout=subprocess.PIPE,stderr=subprocess.PIPE,env=env)
        try:
            with selectors.DefaultSelector() as sel:
                sel.register(self.p.stdout,selectors.EVENT_READ)
                assert sel.select(15),'server startup timeout'
            line=self.p.stdout.readline(); assert line.startswith(b'Listening on 127.0.0.1:'),line
            self.port=int(line.split()[-1])
        except BaseException:
            self.stop(); raise
    def connect(self):
        s=socket.create_connection(('127.0.0.1',self.port),timeout=10);s.settimeout(10);return s
    def finish(self):
        out,err=self.p.communicate(timeout=15);assert self.p.returncode==0,(self.p.returncode,out,err)
    def stop(self):
        if self.p.poll() is None:self.p.kill()
        self.p.communicate(timeout=10)
    def __enter__(self):return self
    def __exit__(self,*_):self.stop()

def request(path=b'/', method=b'GET', headers=b'', body=b''):
    return method+b' '+path+b' HTTP/1.1\r\nHost: localhost\r\n'+headers+b'\r\n'+body

def response(f, head=False):
    line=f.readline(); assert line.startswith(b'HTTP/1.1 '),line
    status=int(line.split()[1]);headers={}
    while True:
        line=f.readline();assert line
        if line==b'\r\n':break
        k,v=line.rstrip(b'\r\n').split(b': ',1);headers[k.lower()]=v
    if head or status==101:return status,headers,b''
    if headers.get(b'transfer-encoding')==b'chunked':
        out=bytearray()
        while True:
            n=int(f.readline().strip(),16)
            if n==0:assert f.read(2)==b'\r\n';break
            part=f.read(n);assert len(part)==n and f.read(2)==b'\r\n';out.extend(part)
        return status,headers,bytes(out)
    n=int(headers.get(b'content-length',b'0')); body=f.read(n);assert len(body)==n
    return status,headers,body

def roundtrip(server,payload,expected,body=None):
    with server.connect() as s:
        s.sendall(payload)
        with s.makefile('rb') as f:
            status,h,b=response(f);assert status==expected,(status,b,payload[:200]);
            if body is not None:assert b==body,(b,body)
            return h,b

def concurrent_cases(exe,env):
    # More than the original five-second idle limit, then a successful request.
    with Server(exe,3,2,2,1500,env=env) as server:
        time.sleep(5.3)
        slow=server.connect();slow.sendall(b'GET / HTTP/1.1\r\nHost:')
        # A slow peer does not prevent another peer within the cap from being served.
        t=time.monotonic();roundtrip(server,request(headers=b'Connection: close\r\n'),200,b'Hello from TJ!\n');elapsed=time.monotonic()-t
        assert elapsed<1.2,elapsed
        with slow,slow.makefile('rb') as f:
            status,_,_=response(f);assert status==408,status
        roundtrip(server,request(b'/health',headers=b'Connection: close\r\n'),200,b'{"status":"ok"}')
        server.finish()
    # When capacity is occupied, excess connection waits in kernel backlog.
    with Server(exe,3,1,1,1500,env=env) as server:
        first=server.connect();first.sendall(b'GET / HTTP/1.1\r\nHost:')
        second=server.connect();second.sendall(request(b'/health'))
        second.settimeout(.2)
        try:
            assert not second.recv(1),'request bypassed concurrency cap'
            raise AssertionError('premature close')
        except socket.timeout:pass
        first.sendall(b' localhost\r\n\r\n')
        with first,first.makefile('rb') as f:assert response(f)[0]==200
        second.settimeout(5)
        with second,second.makefile('rb') as f:assert response(f)[2]==b'{"status":"ok"}'
        roundtrip(server,request(),200,b'Hello from TJ!\n');server.finish()
    print('idle survival, request 408, concurrent progress and admission backpressure PASS',flush=True)

def frame(op,data,masked=True,final=True):
    n=len(data);head=bytes([(0x80 if final else 0)|op]);flag=0x80 if masked else 0
    if n<126:head+=bytes([flag|n])
    elif n<65536:head+=bytes([flag|126])+n.to_bytes(2,'big')
    else:head+=bytes([flag|127])+n.to_bytes(8,'big')
    mask=b'\x12\x34\x56\x78';return head+(mask+bytes(x^mask[i%4] for i,x in enumerate(data)) if masked else data)

def read_frame(f):
    h=f.read(2);assert len(h)==2 and h[0]&0x80 and not h[1]&0x80,h
    n=h[1]
    if n==126:n=int.from_bytes(f.read(2),'big')
    elif n==127:n=int.from_bytes(f.read(8),'big')
    data=f.read(n);assert len(data)==n;return h[0]&15,data

def upgrade(origin=b''):
    return request(b'/socket',headers=b'Upgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Version: 13\r\nSec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==\r\n'+origin)

def framing_cases(exe,env):
    with Server(exe,11,5,4,3000,env=env) as server:
        # Pipelined two requests in a single write; second explicitly closes.
        with server.connect() as s,s.makefile('rb') as f:
            s.sendall(request()+request(b'/health',headers=b'Connection: close\r\n'))
            a=response(f);b=response(f);assert a[0]==200 and a[1][b'connection']==b'keep-alive' and b[2]==b'{"status":"ok"}' and b[1][b'connection']==b'close'
        # Chunked body + pipelined request, split at several boundary positions.
        with server.connect() as s,s.makefile('rb') as f:
            payload=request(b'/echo',b'POST',b'Transfer-Encoding: chunked\r\n',b'3;x=y\r\n{"a\r\n4\r\n":1}\r\n0\r\n\r\n')+request(b'/health',headers=b'Connection: close\r\n')
            for i in range(0,len(payload),7):s.sendall(payload[i:i+7])
            assert response(f)[2]==b'{"a":1}';assert response(f)[2]==b'{"status":"ok"}'
        for payload in [request(b'/echo',b'POST',b'Transfer-Encoding: chunked\r\nContent-Length: 0\r\n'), request(b'/echo',b'POST',b'Transfer-Encoding: chunked\r\n',b'1;=y\r\n0\r\n0\r\n\r\n'),request(b'/user/%2e%2e')]:
            roundtrip(server,payload,400)
        h,b=roundtrip(server,request(b'/app'),200);assert b'TJ native web server' in b and h[b'x-content-type-options']==b'nosniff'
        h,b=roundtrip(server,request(b'/style.css'),200);assert b'body{' in b
        body=b'name=%3Cscript%3E';h,b=roundtrip(server,request(b'/form',b'POST',b'Content-Type: application/x-www-form-urlencoded\r\nContent-Length: '+str(len(body)).encode()+b'\r\n',body),200);assert b'&lt;script&gt;' in b and b'<script>' not in b
        _,b=roundtrip(server,request(b'/events'),200);assert b'event: status\nid: 1\ndata: ready\n\n' in b and b'data: done\ndata: TJ\n\n' in b
        with server.connect() as s,s.makefile('rb') as f:
            s.sendall(upgrade()+frame(1,b'hello'));status,h,_=response(f);assert status==101 and h[b'sec-websocket-accept']==b's3pPLMBiTxaQ9kYGzzhZRbK+xOo='
            assert read_frame(f)==(1,b'hello');s.sendall(frame(2,b'\0\xff'*100));assert read_frame(f)==(2,b'\0\xff'*100)
            s.sendall(frame(9,b'ping'));assert read_frame(f)==(10,b'ping')
            s.sendall(frame(1,b'\xc3',final=False)+frame(9,b'fragment-ping')+frame(0,b'\xa9'));assert read_frame(f)==(10,b'fragment-ping');assert read_frame(f)==(1,'é'.encode())
            s.sendall(frame(8,b'\x03\xe8'));assert read_frame(f)==(8,b'\x03\xe8')
        with server.connect() as s,s.makefile('rb') as f:
            s.sendall(upgrade());assert response(f)[0]==101;s.sendall(frame(1,b'bad',False))
            # Invalid unmasked bytes can remain unread; TCP may reset instead of
            # delivering the best-effort protocol-error close frame.
            try:
                assert read_frame(f)==(8,b'\x03\xea')
            except ConnectionResetError:pass
        server.finish()
    print('keep-alive, pipelining, chunked framing, static/form/HTML, SSE, masked WebSocket PASS',flush=True)

def certificates(temp):
    cert=temp/'tls-cert.pem';key=temp/'tls-key.pem'
    run(['openssl','req','-x509','-newkey','rsa:2048','-nodes','-keyout',key,'-out',cert,'-days','1','-subj','/CN=127.0.0.1','-addext','subjectAltName=IP:127.0.0.1,DNS:localhost','-addext','basicConstraints=critical,CA:TRUE','-addext','keyUsage=critical,digitalSignature,keyCertSign,keyEncipherment'])
    return cert,key

def tls_cases(server_exe,client_exe,temp,env):
    cert,key=certificates(temp)
    # TJ server, Python verified client. A plaintext peer and rejected certificate
    # must not kill the listener. All connections counted, even failed handshakes.
    with Server(server_exe,4,5,3,4000,cert,key,env=env) as server:
        ctx=ssl.create_default_context(cafile=str(cert));ctx.minimum_version=ssl.TLSVersion.TLSv1_2
        with server.connect() as raw,ctx.wrap_socket(raw,server_hostname='127.0.0.1') as s,s.makefile('rb') as f:
            s.sendall(request()+request(b'/health',headers=b'Connection: close\r\n'));assert response(f)[0]==200;assert response(f)[2]==b'{"status":"ok"}'
        with server.connect() as s:s.sendall(request());s.shutdown(socket.SHUT_WR)
        with server.connect() as raw:
            try:
                ssl.create_default_context().wrap_socket(raw,server_hostname='127.0.0.1');raise AssertionError('untrusted cert accepted')
            except ssl.SSLCertVerificationError:pass
        with server.connect() as raw,ctx.wrap_socket(raw,server_hostname='localhost') as s,s.makefile('rb') as f:
            s.sendall(request(headers=b'Connection: close\r\n'));assert response(f)[0]==200
        server.finish()
    # Python TLS server, TJ verified client (IP + DNS, untrusted + mismatch).
    ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);ctx.load_cert_chain(cert,key)
    for name,ca,ok in [('127.0.0.1',str(cert),True),('localhost',str(cert),True),('wrong.invalid',str(cert),False),('localhost','',False)]:
        with socket.socket() as listener:
            listener.bind(('127.0.0.1',0));listener.listen();listener.settimeout(8)
            p=subprocess.Popen([str(client_exe),str(listener.getsockname()[1]),name,ca],stdout=subprocess.PIPE,stderr=subprocess.PIPE,env=env)
            try:
                with listener.accept()[0] as raw:
                    raw.settimeout(8)
                    try:
                        with ctx.wrap_socket(raw,server_side=True) as s:
                            data=b''
                            while len(data)<6:
                                part=s.recv(6-len(data));assert part;data+=part
                            assert data==bytes.fromhex('007f80ff544a');s.sendall(data)
                    except ssl.SSLError:
                        if ok:raise
                out,err=p.communicate(timeout=8)
                if ok:assert p.returncode==0 and out==b'TLS PASS\n',(p.returncode,out,err)
                else:assert p.returncode==1 and b'TLS handshake' in err,(p.returncode,out,err)
            finally:
                if p.poll() is None:p.kill();p.wait()
    print('native TLS client/server: verified IP and DNS, trust/hostname failures, plaintext isolation PASS',flush=True)

if __name__=='__main__':
    import argparse
    ap=argparse.ArgumentParser();ap.add_argument('compilers',nargs='*',default=['./tjc','./tjc-stage2-rebuilt']);ap.add_argument('--skip-tls',action='store_true',help='explicitly skip tests on machines without OpenSSL 3');args=ap.parse_args()
    with tempfile.TemporaryDirectory(prefix='tj-web-extended-') as td:
        temp=Path(td)
        for cc in args.compilers:
            print(cc,flush=True);unit=temp/'unit';demo=temp/'demo';client=temp/'client'
            for profile in ('-O0','-O3','-Os'):
                build(cc,'examples/phase_i_web_features_test.tj',unit,profile)
                for gc in ('full','generational'):
                    assert run([unit],dict(ENV,TJ_GC_MODE=gc,TJ_GC_STRESS_EVERY='1')).stdout==b'sessions PASS\nweb features PASS\n'
            print('6 profile/GC web feature executions PASS',flush=True)
            build(cc,'examples/phase_i_server_lifecycle_test.tj',unit)
            for fiber in ('0','1'):
                for gc in ('full','generational'):
                    assert run([unit],dict(ENV,TJ_ENABLE_FIBERS=fiber,TJ_GC_MODE=gc,TJ_GC_STRESS_EVERY='1')).stdout==b'server lifecycle PASS\n'
            print('4 server stop/cancellation GC executions PASS',flush=True)
            build(cc,'examples/tj-web-demo.tj',demo)
            build(cc,'examples/phase_i_tls_client.tj',client)
            for fibers in ('0','1'):
                env=dict(ENV,TJ_ENABLE_FIBERS=fibers)
                print('scheduler fibers='+fibers,flush=True);concurrent_cases(demo,env);framing_cases(demo,env)
                if not args.skip_tls:tls_cases(demo,client,temp,env)
                else:print('native TLS SKIPPED by explicit request',flush=True)
    print('extended Phase I qualification PASS',flush=True)
