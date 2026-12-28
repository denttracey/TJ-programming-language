#!/usr/bin/env python3
"""Run a test/build command with an isolated environment and group timeout."""
import argparse
import os
import shlex
import signal
import subprocess
import sys
import time
from pathlib import Path

def linux_sample(pid):
    """Best-effort snapshot before termination; never hide the original timeout."""
    dest = Path(os.environ.get("TJ_TIMEOUT_DIR", "."))
    try:
        dest.mkdir(parents=True, exist_ok=True)
        with (dest / f"tj-timeout-{pid}.txt").open("w") as out:
            for task in sorted(Path(f"/proc/{pid}/task").glob("*")):
                print(f"\n=== thread {task.name} ===", file=out)
                for name in ("status", "wchan", "syscall", "stack", "schedstat"):
                    try:
                        print(f"{name}: { (task / name).read_text().strip() }", file=out)
                    except OSError as exc:
                        print(f"{name}: unavailable ({exc})", file=out)
    except OSError as exc:
        print(f"[DIAGNOSTIC] {exc}", file=sys.stderr)

p = argparse.ArgumentParser()
p.add_argument('--timeout', type=float, default=180)
p.add_argument('--compiler', action='store_true', help='remove runtime stress knobs')
p.add_argument('--retry-tsan', action='store_true', help='retry only known startup mapping failures')
p.add_argument('command', nargs=argparse.REMAINDER)
a = p.parse_args()
cmd = a.command[1:] if a.command[:1] == ['--'] else a.command
if not cmd or a.timeout <= 0:
    p.error('positive timeout and command required')
env = os.environ.copy()
if a.compiler:
    for key in list(env):
        if key.startswith('TJ_GC_') or key.startswith('TJ_IO_'):
            env.pop(key, None)
    for key in ('TJ_DISABLE_GC', 'TJ_REQUIRE_GC', 'TJ_GC_STATUS', 'TJ_GC_TRACE',
                'TJ_GC_STRESS_EVERY', 'TJ_GC_MIN_BYTES', 'TJ_DISABLE_TLAB',
                'TJ_DISABLE_OWNERSHIP', 'TJ_RUNTIME_PROFILE', 'TJ_PARALLEL_TRACE',
                'TJ_ENABLE_FIBERS', 'TJ_POOL_INITIAL_WORKERS', 'TJ_GC_WORKERS',
                'TJ_GC_PARALLEL_MIN_OBJECTS', 'TJ_GC_ADAPTIVE', 'TJ_GC_AUTO_MAX_WORKERS'):
        env.pop(key, None)
print(f'[RUN] {shlex.join(cmd)} (timeout {a.timeout:g}s)', file=sys.stderr, flush=True)
start = time.monotonic()
for attempt in range(20 if a.retry_tsan else 1):
    proc = subprocess.Popen(cmd, env=env, start_new_session=True,
                            stdout=subprocess.PIPE if a.retry_tsan else None,
                            stderr=subprocess.STDOUT if a.retry_tsan else None)
    try:
        out, _ = proc.communicate(timeout=a.timeout)
    except (subprocess.TimeoutExpired, KeyboardInterrupt) as e:
        if isinstance(e, subprocess.TimeoutExpired) and sys.platform.startswith("linux"):
            linux_sample(proc.pid)
        # On macOS collect a short sample while the target is alive.
        if isinstance(e, subprocess.TimeoutExpired) and sys.platform == 'darwin':
            try:
                subprocess.run(['sample', str(proc.pid), '2', '-file',
                                f'tj-timeout-{proc.pid}.txt'], timeout=8, check=False)
            except (OSError, subprocess.TimeoutExpired):
                pass
        try:
            os.killpg(proc.pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
        try:
            out, _ = proc.communicate(timeout=5)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            out, _ = proc.communicate()
        if out:
            sys.stdout.buffer.write(out)
        print(f'[TIMEOUT/INTERRUPTED] {shlex.join(cmd)}', file=sys.stderr, flush=True)
        sys.exit(124 if isinstance(e, subprocess.TimeoutExpired) else 130)
    if out:
        if (a.retry_tsan and proc.returncode and b'ThreadSanitizer: unexpected memory mapping' in out
                and b'WARNING: ThreadSanitizer' not in out):
            print(f'[RETRY] TSan startup mapping collision ({attempt + 1}/20)', file=sys.stderr, flush=True)
            continue
        sys.stdout.buffer.write(out)
        sys.stdout.buffer.flush()
    print(f'[{"PASS" if proc.returncode == 0 else "FAIL"}] {time.monotonic()-start:.2f}s', file=sys.stderr, flush=True)
    sys.exit(proc.returncode if proc.returncode >= 0 else 128-proc.returncode)
print('[FAIL] TSan initialization failed after 20 attempts', file=sys.stderr)
sys.exit(1)
