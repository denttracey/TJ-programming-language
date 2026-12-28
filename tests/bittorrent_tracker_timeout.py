#!/usr/bin/env python3
"""A tracker that accepts TCP but never responds must time out."""
import socket, subprocess, sys, threading, time
from concurrent.futures import ThreadPoolExecutor

def test(binary):
    with socket.socket() as listener:
        listener.bind(('127.0.0.1', 0))
        listener.listen()
        done = threading.Event()
        def stall():
            with listener.accept()[0] as conn:
                conn.recv(8192)
                done.wait(30)
        threading.Thread(target=stall, daemon=True).start()
        start = time.monotonic()
        try:
            result = subprocess.run([binary, str(listener.getsockname()[1])], capture_output=True, text=True, timeout=27)
            elapsed = time.monotonic() - start
            assert result.returncode == 0 and 'timed out' in result.stdout.lower(), result
            assert 18 <= elapsed < 27, elapsed
            print(f'{binary}: bounded tracker timeout: PASS ({elapsed:.1f}s)')
        finally:
            done.set()

with ThreadPoolExecutor() as pool:
    list(pool.map(test, sys.argv[1:]))
