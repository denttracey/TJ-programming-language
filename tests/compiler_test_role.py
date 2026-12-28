"""Identify TJ CLI by advertised commands, independently of its filename."""
import re
import subprocess


def is_selfhost(compiler, env):
    r = subprocess.run([str(compiler), '--help'], env=env, capture_output=True, timeout=30)
    output = r.stdout + r.stderr
    match = re.search(rb'Usage: tjc <([^>]+)>', output)
    if r.returncode not in (0, 2) or match is None:
        raise RuntimeError(f'{compiler}: unrecognized compiler CLI: {output!r}')
    commands = set(match.group(1).split(b'|'))
    if not {b'run', b'check', b'emit-ir', b'build'}.issubset(commands):
        raise RuntimeError(f'{compiler}: unexpected commands: {commands!r}')
    return b'vm-run' not in commands
