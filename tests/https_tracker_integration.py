#!/usr/bin/env python3
"""Local HTTPS tracker integration test for Stage 0 and Stage 2 native runtimes."""
import os
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
COMPILERS = sys.argv[1:]
if not COMPILERS:
    raise SystemExit("usage: https_tracker_integration.py COMPILER [COMPILER ...]")

class QuietHTTPServer(HTTPServer):
    def handle_error(self, request, client_address):
        pass

class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        body = b"d8:intervali1800e5:peers0:e"
        self.send_response(200)
        self.send_header("Content-Type", "text/plain")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
    def log_message(self, *_):
        pass

with tempfile.TemporaryDirectory(prefix="tj-https-tracker-") as td:
    td = Path(td)
    cert = td / "ca-cert.pem"
    key = td / "server-key.pem"
    subprocess.run([
        "openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes",
        "-keyout", str(key), "-out", str(cert), "-days", "1",
        "-subj", "/CN=127.0.0.1",
        "-addext", "subjectAltName=IP:127.0.0.1",
        "-addext", "basicConstraints=critical,CA:TRUE",
        "-addext", "keyUsage=critical,digitalSignature,keyCertSign,keyEncipherment",
    ], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    httpd = QuietHTTPServer(("0.0.0.0", 0), Handler)
    port = httpd.server_address[1]
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(cert, key)
    httpd.socket = context.wrap_socket(httpd.socket, server_side=True)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        source = ROOT / "examples/bt_https_tracker_test.tj"
        for index, compiler in enumerate(COMPILERS):
            binary = td / f"https-tracker-{index}"
            env = os.environ.copy()
            env["TJ_PATH"] = str(ROOT)
            env["SSL_CERT_FILE"] = str(cert)
            subprocess.run(
                [str(ROOT / compiler) if not os.path.isabs(compiler) else compiler,
                 "build", str(source), "-o", str(binary)],
                cwd=ROOT, env=env, check=True, timeout=90,
            )
            result = subprocess.run(
                [str(binary), str(port)], cwd=ROOT, env=env, text=True,
                capture_output=True, check=False, timeout=20,
            )
            lines = result.stdout.strip().splitlines()
            if result.returncode != 0 or lines != ["true", "1800"]:
                raise AssertionError(f"{compiler}: unexpected HTTPS tracker result (exit {result.returncode}): {result.stdout!r} {result.stderr!r}")
            print(f"HTTPS tracker TLS + announce passed: {compiler}")
    finally:
        httpd.shutdown()
