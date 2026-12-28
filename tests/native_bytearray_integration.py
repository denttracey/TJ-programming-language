#!/usr/bin/env python3
"""Run compiled examples/native_bytearray_test.tj on each compiler stage."""
import os
import pathlib
import re
import subprocess
import sys
import tempfile

for binary in sys.argv[1:]:
    binary = str(pathlib.Path(binary).resolve())
    env = dict(os.environ, TJ_REQUIRE_GC='1', TJ_GC_STRESS_EVERY='1',
               TJ_GC_STATUS='1', TJ_GC_TRACE='1')
    env.pop('TJ_DISABLE_GC', None)
    with tempfile.TemporaryDirectory(prefix='tj-bytearray-') as temp:
        path = pathlib.Path(temp) / 'piece.bin'
        p = subprocess.run([binary, str(path)], env=env, text=True,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                           timeout=120)
        assert p.returncode == 0, p.stdout + p.stderr[-8000:]
        assert 'Native bytearray: PASS' in p.stdout, p.stdout
        assert 'native mark/sweep GC (compiler roots)' in p.stderr, p.stderr[:1000]
        samples = re.findall(r'TJ GC: collections=(\d+)', p.stderr)
        assert samples and int(samples[-1]) > 100, 'GC was not exercised'
        assert path.read_bytes() == bytes.fromhex('00017f80ff' * 2)
        print(f'{binary}: {samples[-1]} collections, exact binary file and alias/snapshot/range checks: PASS', flush=True)
