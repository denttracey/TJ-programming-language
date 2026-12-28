#!/usr/bin/env python3
"""Verify compiler roots under forced native collection on either platform.
Pass the stage-0 and stage-2 binaries of examples/native_gc_roots_test.tj.
"""
import os
import re
import subprocess
import sys

if len(sys.argv) < 2:
    raise SystemExit('usage: native_gc_roots_integration.py ROOTS_BINARY [ROOTS_BINARY ...]')
for binary in sys.argv[1:]:
    env = dict(os.environ, TJ_REQUIRE_GC='1', TJ_GC_STATUS='1', TJ_GC_TRACE='1',
               TJ_GC_STRESS_EVERY='127', TJ_GC_MIN_BYTES='65536')
    env.pop('TJ_DISABLE_GC', None)
    result = subprocess.run([os.path.abspath(binary)], env=env, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, text=True, timeout=120)
    assert result.returncode == 0, result.stdout[-8000:]
    assert 'native mark/sweep GC (compiler roots)' in result.stdout, result.stdout[:1000]
    assert 'Native GC roots: PASS' in result.stdout, result.stdout[-1000:]
    samples = [(int(c), int(live)) for c,live in re.findall(r'TJ GC: collections=(\d+) live=(\d+)', result.stdout)]
    assert samples and samples[-1][0] >= 100, 'stress run did not exercise collection'
    assert max(live for _,live in samples) < 1024*1024, 'unexpected retained heap growth'
    print(f'{binary}: {samples[-1][0]} collections, final live heap {samples[-1][1]} bytes: PASS', flush=True)
