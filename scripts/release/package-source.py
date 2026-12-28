#!/usr/bin/env python3
"""Create a clean TJ source ZIP; do not include generated validation artifacts."""
from pathlib import Path
import sys, zipfile, stat, hashlib, subprocess, json
ROOT=Path(__file__).resolve().parents[2]
subprocess.run([sys.executable,str(ROOT/"scripts/bootstrap/amalgamate-runtime.py"),"--check"],check=True)
if (ROOT/"runtime/tj_runtime.c").read_bytes() != (ROOT/"internal/tj/tj_runtime.c.txt").read_bytes():
    raise SystemExit("embedded runtime differs from canonical runtime")
GENERATED={'compiler_frontend.tj','compiler_driver.tj','checker_smoke.tj','llvm_smoke.tj','string_methods_smoke.tj'}
DIRS={'cmd','internal','runtime','selfhost','lib','examples','tests','bench','docs','dist','scripts','third_party'}
TOP={'README.md','CHANGELOG.md','LICENSE','VERSION','go.mod','go.sum','.gitignore','.clang-format','REBUILD_TJ_TORRENT_MACOS.sh','bench.sh','test.sh'}
def include(p):
    rel=p.relative_to(ROOT); parts=rel.parts; name=p.name
    if len(parts)==1:
        return name in TOP or name.startswith('test-') and name.endswith('.sh')
    if parts[0] not in DIRS or any(x in {'__pycache__','.git','verification'} or x.startswith(('.fetch.',)) for x in parts):
        return False
    if parts[0]=='selfhost' and name in GENERATED:
        return False
    if p.suffix in {'.ll','.tjb','.out','.pyc','.prof','.log','.exit','.o'} or name=='.DS_Store':
        return False
    if parts[:2]==('dist','bin') and name!='.keep':
        return False
    return True
import argparse
parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('--preview',action='store_true',help='package an explicitly unqualified development preview')
parser.add_argument('--evidence',nargs=2,type=Path,help='complete Linux and macOS release evidence directories')
parser.add_argument('output',type=Path)
args=parser.parse_args()
if not args.preview:
    if not args.evidence:
        raise SystemExit('RELEASE BLOCKED: Linux and macOS correctness/security/performance evidence required; --preview is development-only')
    subprocess.run([sys.executable,str(ROOT/'scripts/test/check-consolidated-manifest.py')],check=True)
    subprocess.run([sys.executable,str(ROOT/'scripts/release/verify-release-evidence.py'),*[str(x.resolve()) for x in args.evidence]],check=True)
    if subprocess.run(['sh',str(ROOT/'selfhost/strict-bootstrap.sh')],cwd=ROOT).returncode:
        raise SystemExit('RELEASE BLOCKED: strict unified bootstrap failed; use --preview only for development archives')
else:
    print('PREVIEW ONLY: strict unified release qualification not asserted',file=sys.stderr)
out=args.output.resolve()
files=[p for p in ROOT.rglob('*') if p.is_file() and not p.is_symlink() and include(p) and p.resolve()!=out]
manifest_file=ROOT/'docs/releases/CONSOLIDATED_MANIFEST.json'
manifest=json.loads(manifest_file.read_text())
actual={p.relative_to(ROOT).as_posix():hashlib.sha256(p.read_bytes()).hexdigest() for p in files if p!=manifest_file}
if actual!=manifest['sha256']:
    raise SystemExit('PACKAGE BLOCKED: exact shipped-file manifest differs from current source')
with zipfile.ZipFile(out,'w',compression=zipfile.ZIP_DEFLATED,compresslevel=9) as z:
    for p in sorted(files):
        info=zipfile.ZipInfo('tj-src/'+p.relative_to(ROOT).as_posix(),date_time=(1980,1,1,0,0,0)); info.create_system=3
        info.external_attr=(stat.S_IFREG | stat.S_IMODE(p.stat().st_mode)) << 16
        z.writestr(info,p.read_bytes(),compress_type=zipfile.ZIP_DEFLATED,compresslevel=9)
with zipfile.ZipFile(out) as z:
    assert z.testzip() is None
print(f'{len(files)} files, {out.stat().st_size} bytes, sha256={hashlib.sha256(out.read_bytes()).hexdigest()}')
