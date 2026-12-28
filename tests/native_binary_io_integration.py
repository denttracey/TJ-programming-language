#!/usr/bin/env python3
import os, socket, subprocess, sys, tempfile, threading
from pathlib import Path

def run(cmd):
    data = bytes.fromhex('00017f80ff')
    with tempfile.TemporaryDirectory() as d, socket.socket() as server:
        server.bind(('127.0.0.1', 0)); server.listen(); server.settimeout(15)
        errors = []
        def echo():
            try:
                conn, _ = server.accept()
                with conn:
                    conn.settimeout(5)
                    got = b''
                    while len(got) < len(data):
                        chunk = conn.recv(len(data)-len(got))
                        if not chunk: raise EOFError()
                        got += chunk
                    assert got == data
                    conn.sendall(got)
            except Exception as e: errors.append(e)
        t = threading.Thread(target=echo, daemon=True); t.start()
        dest = str(Path(d)/'output.bin')
        p = subprocess.run(cmd+[dest,str(server.getsockname()[1])], capture_output=True, text=True, timeout=20, env=dict(os.environ,TJ_GC_STRESS_EVERY='1'))
        t.join(16)
        assert p.returncode == 0 and 'Native binary IO: PASS' in p.stdout, p.stdout+p.stderr
        assert not errors and not t.is_alive(), errors
        assert Path(dest).read_bytes() == b'\0\0'+data+b'\0\0'
        print(' '.join(cmd)+': PASS')
if __name__ == '__main__':
    for binary in sys.argv[1:]: run([binary])
