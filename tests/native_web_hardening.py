#!/usr/bin/env python3
"""Local hardening regression; no external network or app dependencies."""
import argparse,gzip,json,os,random,socket,ssl,subprocess,tempfile
from pathlib import Path
from native_web import ENV,build,run,tcp_echo
from native_web_extended import Server,request,response,roundtrip,frame,read_frame,upgrade,certificates

def live(exe,env):
    # Seeded malformed framing: every case must reject; valid request afterwards.
    rng=random.Random(42)
    bad=[b'Transfer-Encoding: chunked\r\nTrailer: Authorization\r\n',b'Transfer-Encoding: chunked\r\nTrailer: X-Checksum-A\r\n']
    payloads=[request(b'/echo',b'POST',bad[0],b'0\r\n\r\n'),request(b'/echo',b'POST',bad[1],b'0\r\nX-Checksum-B: x\r\n\r\n')]
    for _ in range(24):
        token=rng.choice([b'G',b'-',b'+',b' ',b'\x00'])+str(rng.randrange(10)).encode()
        payloads.append(request(b'/echo',b'POST',b'Transfer-Encoding: chunked\r\n',token+b'\r\n0\r\n\r\n'))
    with Server(exe,len(payloads)+5,1,4,3000,env=env) as s:
        for p in payloads:roundtrip(s,p,400)
        roundtrip(s,request(b'/health'),200,b'{"status":"ok"}')
        roundtrip(s,upgrade().replace(b'Version: 13',b'Version: 12'),426)
        for op,data,code in [(1,b'\xff',1007),(8,b'\x03\xed',1002),(0,b'bad',1002)]:
            with s.connect() as raw,raw.makefile('rb') as f:
                raw.sendall(upgrade());assert response(f)[0]==101
                raw.sendall(frame(op,data));assert read_frame(f)==(8,code.to_bytes(2,'big'))
        s.finish()
    print('malformed HTTP, WebSocket close codes and version negotiation PASS',flush=True)

def tls_checks(exe,client,tmp):
    cert,key=certificates(tmp)
    ctx=ssl.create_default_context(cafile=str(cert));ctx.maximum_version=ssl.TLSVersion.TLSv1_2
    with Server(exe,2,1,2,5000,cert,key) as s:
        session=None
        for i in range(2):
            with s.connect() as raw,ctx.wrap_socket(raw,server_hostname='localhost',session=session) as c,c.makefile('rb') as f:
                assert c.session_reused==bool(i)
                c.sendall(request());assert response(f)[0]==200;session=c.session
        s.finish()
    with Server(exe,2,1,2,5000,cert,key,cert) as s:
        with s.connect() as raw:
            try:
                with ctx.wrap_socket(raw,server_hostname='localhost') as c:
                    c.sendall(request());assert not c.recv(4096)
            except (ssl.SSLError,ConnectionResetError,BrokenPipeError):pass
        ctx.load_cert_chain(cert,key)
        with s.connect() as raw,ctx.wrap_socket(raw,server_hostname='localhost') as c,c.makefile('rb') as f:
            c.sendall(request());assert response(f)[0]==200
        s.finish()
    # The TJ client shares a context over two TLS 1.2 connections.
    ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);ctx.maximum_version=ssl.TLSVersion.TLSv1_2;ctx.load_cert_chain(cert,key)
    with socket.socket() as l:
        l.bind(('127.0.0.1',0));l.listen();l.settimeout(10)
        p=subprocess.Popen([str(client),str(l.getsockname()[1]),str(cert),'',''],env=ENV,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
        try:
            for i in range(2):
                with l.accept()[0] as raw,ctx.wrap_socket(raw,server_side=True) as c:
                    c.settimeout(8);data=b''
                    while len(data)<4:
                        part=c.recv(4-len(data));assert part;data+=part
                    assert data==b'ping' and c.session_reused==bool(i);c.sendall(b'pong')
                    try:c.unwrap().close()
                    except (OSError,ssl.SSLError):pass
            out,err=p.communicate(timeout=10);assert p.returncode==0 and out==b'false\ntrue\n',(out,err)
        finally:
            if p.poll() is None:p.kill();p.wait()
    print('TLS server/client context reuse, TLS 1.2 resumption, mutual TLS PASS',flush=True)

if __name__=='__main__':
    ap=argparse.ArgumentParser();ap.add_argument('compilers',nargs='*',default=['./tjc','./tjc-stage2-rebuilt']);ap.add_argument('--skip-tls',action='store_true');args=ap.parse_args()
    for cc in args.compilers:
        with tempfile.TemporaryDirectory(prefix='tj-hardening-') as t:
            tmp=Path(t)
            for profile in ('-O0','-O3','-Os'):
                for fixture,expected in [('phase_i_callable_parallel_test',b'parallel callable iteration PASS\n'),('phase_i_derived_json_test',b'{"name":"TJ","active":true,"address":{"city":"Detroit","postal":42},"aliases":["one","two"],"scores":{"a":7},"nickname":null}\n'),('phase_i_hardening_test',b'hardening PASS\n'),('phase_i_security_edges_test',b'security edges PASS\n')]:
                    exe=tmp/fixture;build(cc,'examples/'+fixture+'.tj',exe,profile)
                    for fibers in ('0','1'):
                        out=run([exe,*([tmp] if fixture=='phase_i_hardening_test' else [])],dict(ENV,TJ_ENABLE_FIBERS=fibers,TJ_GC_STRESS_EVERY='1'),timeout=120).stdout;assert out==expected,(fixture,out)
                        if fixture=='phase_i_hardening_test':
                            assert (tmp/'upload').read_bytes()==b'\x00\xff\x80'
                            assert gzip.decompress((tmp/'gzip').read_bytes())==b'hello world '*256
                            assert json.loads((tmp/'sessions').read_bytes())[0]['principal']=='alice'
                            assert all((tmp/name).stat().st_mode&0o777==0o600 for name in ('upload','gzip','sessions'))
                print(f'{cc} {profile}: callable, generated serializer, JSON/chunk/multipart/session/auth/gzip matrix PASS',flush=True)
            probe=tmp/'private-probe.tj';probe.write_text('import "native/filesystem"\nfn main():\n    let path = arg(0)\n    var rejectedRead = false\n    var rejectedWrite = false\n    try:\n        privateFileRead(path)\n    catch err:\n        rejectedRead=true\n    try:\n        privateFileReplace(path,"bad".encode())\n    catch err:\n        rejectedWrite=true\n    if !rejectedRead || !rejectedWrite:\n        throw "unsafe storage accepted"\n    println("unsafe storage rejected")\n')
            storage=tmp/'private-probe';build(cc,probe,storage)
            original=tmp/'unsafe';original.write_bytes(b'unchanged');original.chmod(0o644)
            link=tmp/'link';link.symlink_to(original);hardlink=tmp/'hardlink';hardlink.hardlink_to(original)
            for path in (original,link,hardlink,tmp):
                assert run([storage,path]).stdout==b'unsafe storage rejected\n'
            assert original.read_bytes()==b'unchanged'
            dns=tmp/'dns';build(cc,'examples/phase_i_dns_test.tj',dns);tcp_echo(dns)
            server=tmp/'server';build(cc,'examples/tj-web-demo.tj',server)
            for fibers in ('0','1'):live(server,dict(ENV,TJ_ENABLE_FIBERS=fibers))
            if not args.skip_tls:
                client=tmp/'client';build(cc,'examples/phase_i_tls_context_test.tj',client);tls_checks(server,client,tmp)
        print(f'{cc}: hardening PASS',flush=True)
