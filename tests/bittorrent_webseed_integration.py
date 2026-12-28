#!/usr/bin/env python3
"""BEP 19 fallback: exact ranges, verified writes, corruption and restart."""
import hashlib
import http.server
import os
import pathlib
import subprocess
import sys
import tempfile
import threading
import time

DATA = bytes(range(256)) * 129 + b'last piece\x00\xff'
PIECE = 16384

def bencode(x):
    if isinstance(x, int): return b'i' + str(x).encode() + b'e'
    if isinstance(x, bytes): return str(len(x)).encode() + b':' + x
    if isinstance(x, list): return b'l' + b''.join(map(bencode, x)) + b'e'
    if isinstance(x, dict): return b'd' + b''.join(bencode(k) + bencode(x[k]) for k in sorted(x)) + b'e'
    raise TypeError(x)

class Seed(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path.startswith('/announce'):
            body = bencode({b'failure reason': b'fixture tracker unavailable'})
            self.send_response(200)
        else:
            assert self.path == '/files/test%20file.iso', self.path
            start, end = map(int, self.headers['Range'].removeprefix('bytes=').split('-'))
            with self.server.lock:
                self.server.ranges.append((start, end))
                self.server.active += 1
                self.server.peak = max(self.server.peak, self.server.active)
            time.sleep(.12)
            with self.server.lock:
                self.server.active -= 1
            body = DATA[start:end+1]
            if self.server.corrupt and start == PIECE:
                body = bytes([body[0] ^ 1]) + body[1:]
            self.send_response(206)
            self.send_header('Content-Range', f'bytes {start}-{end}/{len(DATA)}')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)
    def log_message(self, *_): pass

for binary in sys.argv[1:]:
    server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Seed)
    server.ranges = []
    server.lock = threading.Lock()
    server.active = 0
    server.peak = 0
    server.corrupt = True
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f'http://127.0.0.1:{server.server_port}'.encode()
    hashes = b''.join(hashlib.sha1(DATA[i:i+PIECE]).digest() for i in range(0, len(DATA), PIECE))
    torrent = bencode({b'announce': base+b'/announce', b'info': {b'length': len(DATA), b'name': b'test file.iso', b'piece length': PIECE, b'pieces': hashes, b'private': 1}, b'url-list': [base+b'/files/']})
    try:
        with tempfile.TemporaryDirectory() as tmp:
            t = pathlib.Path(tmp)/'test.torrent'; t.write_bytes(torrent)
            dest = pathlib.Path(tmp)/'output.iso'
            cmd = [os.path.abspath(binary), 'download', str(t), str(dest), '500', '2', '0']
            bad = subprocess.run(cmd, capture_output=True, text=True, timeout=15)
            assert bad.returncode != 0 and 'web seed fallback failed' in bad.stdout.lower(), bad.stdout
            assert dest.read_bytes()[:PIECE] == DATA[:PIECE]
            assert dest.read_bytes()[PIECE:PIECE*2] != DATA[PIECE:PIECE*2]
            server.corrupt = False; server.ranges.clear(); server.peak = 0
            good = subprocess.run(cmd, capture_output=True, text=True, timeout=15)
            assert good.returncode == 0, good.stdout + good.stderr
            assert dest.read_bytes() == DATA
            assert sorted(server.ranges) == [(PIECE, PIECE*2-1), (PIECE*2, len(DATA)-1)], server.ranges
            assert server.peak >= 2, "parallel ranges did not overlap"
            assert 'Web seed verified' in good.stdout
            server.ranges.clear()
            repeat = subprocess.run(cmd, capture_output=True, text=True, timeout=15)
            assert repeat.returncode == 0 and not server.ranges, repeat.stdout
            print(f'{binary}: parallel web-seed ranges, SHA-1 rejection, disk resume, final exact file: PASS')
    finally:
        server.shutdown(); server.server_close()
