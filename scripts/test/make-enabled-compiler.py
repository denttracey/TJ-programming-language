#!/usr/bin/env python3
"""Create a compiler launcher that preserves requested feature flags across sanitized envs.
Functional qualification defaults to O3; explicitly requested profiles remain unchanged.
No changes to application runtime environments, and no silent fallback to another compiler.
"""
import argparse, pathlib, re, shlex
p=argparse.ArgumentParser(description=__doc__)
p.add_argument('compiler',type=pathlib.Path);p.add_argument('output',type=pathlib.Path);p.add_argument('features',nargs='+');a=p.parse_args()
c=a.compiler.resolve(strict=True)
if not c.is_file(): raise SystemExit('compiler is not a file')
if a.output.resolve()==c: raise SystemExit('refusing to overwrite compiler')
if any(not re.fullmatch(r'TJ_COMPILER_[A-Z0-9_]+=1',f) for f in a.features): raise SystemExit('invalid feature flag')
command=' '.join(shlex.quote(s) for s in ['env','TJ_COMPILER_BACKEND=strict',*a.features,str(c)])
a.output.write_text('''#!/bin/sh
case "${1:-}" in
build|emit-ir)
    profile=0
    for arg in "$@"; do
        case "$arg" in -O*) profile=1;; esac
    done
    if [ "$profile" = 0 ]; then set -- "$@" -O3; fi
    ;;
esac
exec '''+command+' "$@"\n')
a.output.chmod(0o755)
print(f'Enabled integration driver: {c}; strict backend; default O3; {", ".join(a.features)}')
