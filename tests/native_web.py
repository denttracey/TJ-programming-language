#!/usr/bin/env python3
"""Phase I local TCP, JSON, HTTP and certificate verification qualification."""
import os, sys, socket, ssl, subprocess, tempfile, threading, selectors, time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]; os.chdir(ROOT)
ENV={k:v for k,v in os.environ.items() if k in ("TJ_CACHE_DIR", "TJ_BUILD_SCRIPTS_ROOT") or not k.startswith('TJ_')}
ENV.update(TJ_PATH=str(ROOT),TJ_COMPILER_WORKERS='auto',TJ_GC_MODE='generational',TJ_GC_NURSERY_BYTES='33554432')
# Do not allow inherited proxy settings to redirect local qualification requests.
for key in tuple(ENV):
    if key.lower().endswith('_proxy') or key in ('SSL_CERT_FILE','CURL_CA_BUNDLE'):
        ENV.pop(key)
ENV.update(NO_PROXY='127.0.0.1,localhost',no_proxy='127.0.0.1,localhost')

def run(args, env=ENV, timeout=240, ok=True):
    p=subprocess.run([str(x) for x in args],capture_output=True,env=env,timeout=timeout)
    if ok: assert p.returncode==0,(args,p.returncode,p.stdout,p.stderr)
    return p

def build(cc,path,exe,profile='-O3'):
    run([cc,'build',path,profile,'-o',exe])

def tcp_echo(binary):
    with socket.socket() as listener:
        listener.bind(('127.0.0.1',0)); listener.listen(); listener.settimeout(10)
        p=subprocess.Popen([str(binary),str(listener.getsockname()[1])],stdout=subprocess.PIPE,stderr=subprocess.PIPE,env=dict(ENV,TJ_GC_STRESS_EVERY='1'))
        try:
            with listener.accept()[0] as s:
                s.settimeout(5); data=b''
                while len(data)<6:
                    part=s.recv(6-len(data)); assert part; data+=part
                assert data==bytes.fromhex('007f80ff544a')
                for byte in data: s.sendall(bytes([byte]))
            out,err=p.communicate(timeout=10)
            assert p.returncode==0 and out==b'TCP PASS\n',(p.returncode,out,err)
        finally:
            if p.poll() is None:p.kill();p.wait()

def read_response(s):
    data=bytearray()
    while True:
        try: part=s.recv(65536)
        except ConnectionResetError: break
        if not part:break
        data.extend(part); assert len(data)<2**21
    head,sep,body=bytes(data).partition(b'\r\n\r\n'); assert sep,data
    lines=head.split(b'\r\n');status=int(lines[0].split()[1]);headers=dict(line.split(b': ',1) for line in lines[1:]);
    assert headers[b'Connection']==b'close';return status,headers,body

def web_cases(binary,env=ENV):
    good=lambda line,extra=b'',body=b'':line+b'\r\nHost: localhost\r\n'+extra+b'\r\n'+body
    cases=[
      (good(b'GET / HTTP/1.1'),200,b'Hello from TJ!\n'),
      (good(b'GET /health?foo=1 HTTP/1.1'),200,b'{"status":"ok"}'),
      (good(b'POST /echo HTTP/1.1',b'Content-Length: 7\r\n',b'{"a":1}'),200,b'{"a":1}'),
      (good(b'POST /echo HTTP/1.1',b'Content-Length: 3\r\n',b'[1,'),400,b'invalid JSON'),
      (good(b'GET /not-found HTTP/1.1'),404,b'not found'),
      (good(b'POST / HTTP/1.1'),405,b'method not allowed'),
      (good(b'HEAD / HTTP/1.1'),200,b''),
      (b'GET / HTTP/1.0\r\n\r\n',200,b'Hello from TJ!\n'),
      (b'GET / HTTP/1.1\r\n\r\n',400,b'bad request'),
      (good(b'POST /echo HTTP/1.1',b'Content-Length: 1\r\ncontent-length: 1\r\n',b'0'),400,b'bad request'),
      (good(b'POST /echo HTTP/1.1',b'Content-Length: 0\r\nTransfer-Encoding: chunked\r\n'),400,b'bad request'),
      (good(b'POST /echo HTTP/1.1',b'Content-Length: 9999999999999999999999\r\n'),400,b'bad request'),
      (good(b'GET / HTTP/1.1',b' X-fold: bad\r\n'),400,b'bad request'),
      (good(b'GET / HTTP/1.1',b'X: bad\x00value\r\n'),400,b'bad request'),
      (good(b'GET http://localhost/ HTTP/1.1'),400,b'bad request'),
      (good(b'GET / HTTP/1.1',b'Host: other\r\n'),400,b'bad request'),
      (good(b'POST /echo HTTP/1.1',b'Content-Length: 2\r\n',b'{'),400,b'bad request'),
      (good(b'GET / HTTP/1.1',b'X-Large: '+b'a'*17000+b'\r\n'),400,b'bad request'),
    ]
    p=subprocess.Popen([str(binary),'0',str(len(cases))],stdout=subprocess.PIPE,stderr=subprocess.PIPE,env=dict(env,TJ_GC_STRESS_EVERY='1'))
    try:
        with selectors.DefaultSelector() as sel:
            sel.register(p.stdout,selectors.EVENT_READ)
            assert sel.select(10),'server did not start'
        line=p.stdout.readline(); assert line.startswith(b'Listening on 127.0.0.1:'),line
        port=int(line.split()[-1]);
        for index,(payload,expected,body) in enumerate(cases):
            with socket.create_connection(('127.0.0.1',port),timeout=5) as s:
                s.settimeout(8)
                # The first successful request is deliberately fragmented; others use
                # one send and half-close to test incomplete bodies and framing.
                if index==0:
                    for i in range(0,len(payload),3):s.sendall(payload[i:i+3]);time.sleep(.002)
                else:s.sendall(payload)
                s.shutdown(socket.SHUT_WR)
                status,headers,actual=read_response(s)
                assert status==expected and actual==body,(index,status,actual,expected,body)
                assert int(headers[b'Content-Length'])==(len(b'Hello from TJ!\n') if index==6 else len(actual)),(index,headers,actual)
        out,err=p.communicate(timeout=10);assert p.returncode==0,(p.returncode,out,err)
    finally:
        if p.poll() is None:p.kill();p.wait()
    return len(cases)

class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.server.request_count += 1
        body=b'\x00TJ\xff'; self.send_response(200);self.send_header('Content-Length',str(len(body)));self.end_headers();self.wfile.write(body)
    def log_message(self,*_):pass
class QuietServer(HTTPServer):
    def handle_error(self,*_):pass

def https_cases(binary, temp):
    cert=temp/'cert.pem';key=temp/'key.pem'
    run(['openssl','req','-x509','-newkey','rsa:2048','-nodes','-keyout',key,'-out',cert,'-days','1','-subj','/CN=127.0.0.1','-addext','subjectAltName=IP:127.0.0.1','-addext','basicConstraints=critical,CA:TRUE','-addext','keyUsage=critical,digitalSignature,keyCertSign,keyEncipherment'])
    httpd=QuietServer(('127.0.0.1',0),Handler);httpd.request_count=0
    ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);ctx.load_cert_chain(cert,key);httpd.socket=ctx.wrap_socket(httpd.socket,server_side=True)
    thread=threading.Thread(target=httpd.serve_forever,daemon=True);thread.start()
    try:
        url=f'https://127.0.0.1:{httpd.server_port}/'; trust=dict(ENV,SSL_CERT_FILE=str(cert),CURL_CA_BUNDLE=str(cert))
        assert run([binary,url],trust,timeout=30).stdout==b'200 00544aff\n'
        assert httpd.request_count==1, httpd.request_count
        # Raw HTTP now surfaces native TLS diagnostics instead of a legacy
        # hex-transport prefix. Require a clean exception and no delivered request.
        for bad,env,markers in [
            (url,ENV,(b'certificate',b'cert',b'trust',b'ssl',b'tls')),
            (f'https://localhost:{httpd.server_port}/',trust,
             (b'hostname',b'host name',b'certificate',b'cert',b'subject',b'ssl',b'tls')),
        ]:
            p=run([binary,bad],env,timeout=30,ok=False)
            assert p.returncode==1 and not p.stdout and b'TJ uncaught error:' in p.stderr and any(m in p.stderr.lower() for m in markers),(p.returncode,p.stdout,p.stderr)
            assert httpd.request_count==1, ('untrusted HTTPS request delivered',bad,httpd.request_count)
    finally:
        httpd.shutdown();httpd.server_close();thread.join(timeout=3)
    return 3

if __name__=='__main__':
    with tempfile.TemporaryDirectory(prefix='tj-web-') as td:
        temp=Path(td)
        https_only='--https-only' in sys.argv[1:]
        compilers=[a for a in sys.argv[1:] if a!='--https-only'] or ['./tjc','./tjc-stage2-rebuilt']
        for cc in compilers:
            exe=temp/'unit';count=0
            if https_only:
                build(cc,'examples/phase_i_http_client.tj',exe);n=https_cases(exe,temp)
                print(f'{cc}: {n} HTTPS certificate/hostname cases PASS',flush=True)
                continue
            for fixture,expected in [('phase_i_json_test',b'JSON PASS\n'),('phase_i_http_test',b'HTTP PASS\n')]:
                for profile in ('-O0','-O3','-Os'):
                    build(cc,'examples/'+fixture+'.tj',exe,profile)
                    for gc in ('full','generational'):
                        assert run([exe],dict(ENV,TJ_GC_MODE=gc,TJ_GC_STRESS_EVERY='1')).stdout==expected;count+=1
            print(f'{cc}: {count} JSON/HTTP profile and GC runs PASS',flush=True)
            build(cc,'examples/phase_i_tcp_test.tj',exe);tcp_echo(exe)
            print(f'{cc}: binary TCP echo PASS',flush=True)
            build(cc,'examples/tj-web-demo.tj',exe)
            for fiber in ('0','1'):
                n=web_cases(exe,dict(ENV,TJ_ENABLE_FIBERS=fiber));print(f'{cc}: {n} web requests, fibers={fiber} PASS',flush=True)
            build(cc,'examples/phase_i_http_client.tj',exe);n=https_cases(exe,temp)
            print(f'{cc}: {n} HTTPS certificate/hostname cases PASS',flush=True)
