#!/usr/bin/env python3
"""Compare native SHA-1 to hashlib at padding boundaries and large inputs."""
import hashlib, os, pathlib, subprocess, sys, tempfile
sizes=[0,1,2,55,56,57,63,64,65,119,120,127,128,129,1024,65536,262144,4194304]
with tempfile.TemporaryDirectory() as tmp:
    root=pathlib.Path(tmp); data=hashlib.shake_256(b'TJ SHA1 vectors').digest(max(sizes)); path=root/'data.bin';path.write_bytes(data)
    source=root/'sha.tj'
    lines=['import "native/crypto"','import "native/filesystem"','fn main():']
    for n in sizes:
        expr='bytes.fromhex("")' if n==0 else f'readFileBytesAt(arg(0), 0, {n})'
        lines.append(f'    if sha1Bytes({expr}) != "{hashlib.sha1(data[:n]).hexdigest()}":')
        lines.append(f'        throw "SHA-1 mismatch at {n} bytes"')
    lines.append('    println("SHA-1 reference vectors: PASS")');source.write_text('\n'.join(lines)+'\n')
    for i,compiler in enumerate(sys.argv[1:]):
        exe=root/f'program{i}'; env=dict(os.environ,TJ_GC_MIN_BYTES='268435456');subprocess.run([os.path.abspath(compiler),'build',str(source),'-o',str(exe)],check=True,env=env)
        env.pop('TJ_GC_MIN_BYTES',None);env.update(TJ_REQUIRE_GC='1',TJ_GC_STRESS_EVERY='1');subprocess.run([str(exe),str(path)],check=True,env=env)
