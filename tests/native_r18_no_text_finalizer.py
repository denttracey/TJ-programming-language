#!/usr/bin/env python3
"""The historical finalizer is linked only into Go test binaries."""
import re, subprocess, sys
symbols = subprocess.check_output(['go', 'tool', 'nm', sys.argv[1]], text=True)
assert 'tjlang/internal/tj.LLVMIRWithConfig' in symbols, 'missing production compiler symbols'
legacy = r'\btjlang/internal/tj\.(?:gcRootIR\w*|gcRootFunction|parallelIR|scalarRoundTrip\w*|compactLocalRoots\w*)\b'
found = re.findall(legacy, symbols)
assert not found, found
print('R18 production structured-only finalization: PASS')
