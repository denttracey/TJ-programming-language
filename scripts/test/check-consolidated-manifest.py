#!/usr/bin/env python3
"""Verify the exact shipped files, not generated executables or verification logs."""
import hashlib,json,pathlib,sys
root=pathlib.Path(__file__).resolve().parents[2]
manifest=json.loads((root/'docs/releases/CONSOLIDATED_MANIFEST.json').read_text())
errors=[]
for name,digest in manifest['sha256'].items():
    p=root/name
    if not p.is_file() or hashlib.sha256(p.read_bytes()).hexdigest()!=digest:
        errors.append(name)
if errors:
    print('Source manifest mismatch:',*errors,sep='\n',file=sys.stderr);sys.exit(1)
print(f"Source manifest: {len(manifest['sha256'])} files verified ({manifest['revision']})")
