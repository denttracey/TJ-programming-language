#!/usr/bin/env python3
"""Exercise foreign-thread reads/writes with every generated GC safepoint enabled."""
import http.server, os, socket, subprocess, sys, threading, time

class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        time.sleep(.06)
        body=b'ok' if self.path=='/small' else b'x'*80000
        try:
            self.send_response(200);self.send_header('Content-Length',str(len(body)));self.end_headers();self.wfile.write(body)
        except (BrokenPipeError,ConnectionResetError):pass
    def log_message(self,*_):pass

for binary in sys.argv[1:]:
    with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as udp, http.server.ThreadingHTTPServer(('127.0.0.1',0),Handler) as server:
        udp.bind(('127.0.0.1',0));udp.settimeout(.2);stop=threading.Event();errors=[]
        def echo():
            while not stop.is_set():
                try:msg,addr=udp.recvfrom(1024)
                except socket.timeout:continue
                except OSError:return
                if len(msg)!=3 or msg[:2]!=b'\xab\xcd':errors.append(msg)
                time.sleep(.025)
                udp.sendto(msg,addr)
        t=threading.Thread(target=echo,daemon=True);t.start();threading.Thread(target=server.serve_forever,daemon=True).start()
        try:
            env=dict(os.environ,TJ_REQUIRE_GC='1',TJ_GC_STRESS_EVERY='1',TJ_GC_TRACE='1');env.pop('TJ_DISABLE_GC',None)
            r=subprocess.run([os.path.abspath(binary),str(udp.getsockname()[1]),f'http://127.0.0.1:{server.server_port}'],env=env,capture_output=True,text=True,timeout=20)
            assert r.returncode==0 and 'PASS' in r.stdout and 'TJ GC: collections=' in r.stderr and not errors,(r.returncode,r.stdout,r.stderr[-2000:],errors)
            print(binary+': '+r.stdout.strip()+'; '+r.stderr.splitlines()[-1],flush=True)
        finally:stop.set();server.shutdown();t.join(1)
