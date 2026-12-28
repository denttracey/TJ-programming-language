#!/usr/bin/env python3
"""Use the retained backend for existing test drivers that call build/emit-ir.
A successful exit requires a fresh IR file and retained-path trace; no retry.
"""
import argparse
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile

CALLER = Path.cwd()
from native_strict_cfg_regression import BASE, STRICT, run

def absolute(path):
    return (CALLER / path).resolve()


def compile_strict(compiler, args):
    if len(args) not in (4, 5) or args[0] not in ('build', 'emit-ir'):
        raise ValueError('expected build|emit-ir SOURCE [-O0|-O1|-O2|-O3|-Os] -o OUTPUT')
    command, source = args[:2]
    flags = args[2:]
    profile = '-O3'
    if len(flags) == 3:
        if flags[0] in ('-O0', '-O1', '-O2', '-O3', '-Os'):
            profile, flags = flags[0], flags[1:]
        elif flags[2] in ('-O0', '-O1', '-O2', '-O3', '-Os'):
            profile, flags = flags[2], flags[:2]
        else:
            raise ValueError('invalid optimization profile')
    if len(flags) != 2 or flags[0] != '-o':
        raise ValueError('explicit output path required')
    output = absolute(flags[1])
    source = absolute(source)
    # Never overwrite the source/compiler, and preserve an existing output on
    # failure. The scratch directory is on the output filesystem for os.replace.
    if output in (source, absolute(compiler)):
        raise ValueError('output aliases source or compiler')
    with tempfile.TemporaryDirectory(prefix='.tj-strict-adapter-', dir=output.parent) as td:
        d = Path(td)
        ll = d/'source.ll'
        result = run([compiler, 'emit-ir', source, profile, '-o', ll], dict(STRICT, TJ_COMPILER_TYPED_COVERAGE='1'))
        trace = result.stdout + result.stderr
        sys.stderr.buffer.write(trace)
        if result.returncode or not ll.is_file() or not ll.stat().st_size or b'text_imports=0 legacy_escape=0' not in trace or b'TJ typed fallback' in trace:
            return 1
        if command == 'emit-ir':
            os.replace(ll, output)
            return 0
        program = d/'program'
        result = run(['sh', 'dist/scripts/link-native.sh', 'runtime/tj_runtime.c', ll, program, profile], BASE)
        sys.stderr.buffer.write(result.stdout + result.stderr)
        if result.returncode or not program.is_file() or not program.stat().st_size:
            return 1
        os.replace(program, output)
    return 0


def make_adapter(compiler, output):
    compiler = str(absolute(compiler))
    output = absolute(output)
    output.write_text('#!/bin/sh\nexec '+shlex.quote(sys.executable)+' '+shlex.quote(str(Path(__file__).resolve()))+' --compiler '+shlex.quote(compiler)+' -- "$@"\n')
    output.chmod(0o755)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--compiler', required=True)
    p.add_argument('--make-adapter', type=Path)
    p.add_argument('args', nargs=argparse.REMAINDER)
    a = p.parse_args()
    if a.make_adapter:
        if a.args:
            p.error('no command with --make-adapter')
        make_adapter(a.compiler, a.make_adapter)
        return 0
    args = a.args[1:] if a.args[:1] == ['--'] else a.args
    try:
        return compile_strict(str(absolute(a.compiler)), args)
    except (ValueError, OSError, subprocess.TimeoutExpired) as e:
        print('strict adapter:', e, file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
