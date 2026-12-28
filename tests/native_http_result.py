#!/usr/bin/env python3
"""Typed HTTP result qualification using only a local fixture."""
import http.server
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading

ROOT = Path(__file__).resolve().parents[1]
SOURCE = '''import "lib/http"
fn main():
    match http::getResult(arg(0)):
        Result[http::ClientResponse,string].Ok(reply):
            print(toString(reply.status)+":"+reply.body.hex())
        Result[http::ClientResponse,string].Err(error):
            print("error:"+error)
'''
class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == '/empty':
            body, status = b'', 204
        elif self.path == '/binary':
            body, status = bytes(range(256)), 200
        elif self.path == '/missing':
            body, status = b'not found', 404
        else:
            body, status = b'typed result', 201
        self.send_response(status)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
    def log_message(self, *_):
        pass

def main():
    if len(sys.argv) < 2:
        raise SystemExit("usage: native_http_result.py COMPILER [COMPILER ...]")
    env = dict(os.environ, TJ_PATH=str(ROOT))
    with tempfile.TemporaryDirectory() as work, http.server.HTTPServer(('127.0.0.1', 0), Handler) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            src = Path(work) / 'main.tj'
            src.write_text(SOURCE)
            exe = Path(work) / 'client'
            for compiler in sys.argv[1:]:
                compiler = str(Path(compiler).resolve())
                subprocess.run([compiler, 'build', str(src), '-O3', '-o', str(exe)], env=env, check=True, timeout=180)
                base = f'http://127.0.0.1:{server.server_port}'
                cases = [(base+'/', '201:'+b'typed result'.hex()), (base+'/empty','204:'),
                         (base+'/binary','200:'+bytes(range(256)).hex()),
                         (base+'/missing','404:'+b'not found'.hex()),
                         ('file:///invalid','error:unsupported HTTP URL')]
                for collector in ('full','generational'):
                    for url, expected in cases:
                        got = subprocess.check_output([str(exe), url], env=dict(env,TJ_GC_MODE=collector,TJ_GC_STRESS_EVERY='1'), text=True, timeout=30).strip()
                        if got != expected:
                            raise RuntimeError(f'{compiler}: {collector}: {url}: {got!r}, expected {expected!r}')
                print(f'{compiler}: typed HTTP binary/empty/status/error under both collectors PASS')
        finally:
            server.shutdown()
            thread.join()

if __name__ == '__main__':
    main()
