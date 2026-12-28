#!/usr/bin/env python3
"""Local UDP fixture: load malformed cache, validate response, persist, reuse."""
import os, socket, subprocess, sys, tempfile, threading, time
from pathlib import Path

for binary in sys.argv[1:]:
    with tempfile.TemporaryDirectory() as td, socket.socket(socket.AF_INET6, socket.SOCK_DGRAM) as sock:
        sock.bind(('::1', 0)); sock.settimeout(8)
        port = sock.getsockname()[1]
        cache = Path(td) / 'contacts.bin'
        errors = []
        def serve():
            try:
                for _ in range(2):
                    data, addr = sock.recvfrom(4096)
                    assert b'9:get_peers' in data, data
                    tx = data.split(b'1:t2:', 1)[1][:2]
                    sock.sendto(b'd1:rd2:id20:' + bytes(range(20)) + b'6:valuesl6:' + bytes.fromhex('c0a801011ae1') + b'ee1:t2:' + tx + b'1:y1:re', addr)
            except Exception as exc:
                errors.append(exc)
        thread = threading.Thread(target=serve, daemon=True); thread.start()
        for mode in ('seed', 'reuse'):
            env = dict(os.environ, TJ_REQUIRE_GC='1', TJ_GC_STRESS_EVERY='127')
            env.pop('TJ_DISABLE_GC', None)
            result = subprocess.run([os.path.abspath(binary), str(cache), str(port), mode], env=env, capture_output=True, text=True, timeout=15)
            assert result.returncode == 0 and 'IPv6 routing cache: PASS' in result.stdout, (result.returncode, result.stdout, result.stderr)
            saved = Path(str(cache) + '.routes6.v2').read_bytes()
            assert len(saved) == 42 and 0 <= int(time.time()) - int.from_bytes(saved[:4], 'big') < 60, saved
            assert saved[4:] == bytes(range(20)) + bytes(15) + b'\x01' + port.to_bytes(2,'big'), saved
            assert not Path(str(cache) + '.routes6').exists()
            assert Path(str(cache) + '.node-id').read_bytes() == b'\x01' + bytes(19)
        thread.join(10); assert not errors and not thread.is_alive(), errors
        print(f'{binary}: validated contact cache, malformed/duplicate records, process restart, forced GC: PASS', flush=True)
