#!/usr/bin/env python3
"""Real socket readiness with a fixed native worker count and forced GC."""
import os
import socket
import subprocess
import sys
import time

for binary in sys.argv[1:]:
    for fibers, workers in ((1, 1), (1, 4), (0, 1)):
        parent, child = socket.socketpair()
        try:
            env = dict(os.environ, TJ_ENABLE_FIBERS=str(fibers), TJ_POOL_INITIAL_WORKERS=str(workers),
                       TJ_REQUIRE_GC="1", TJ_GC_STRESS_EVERY="1")
            proc = subprocess.Popen([binary, str(child.fileno())], env=env,
                                    pass_fds=(child.fileno(),), stdout=subprocess.PIPE,
                                    stderr=subprocess.PIPE, text=True)
            try:
                child.close()
                time.sleep(0.10)
                parent.sendall(b"Z")
                out, err = proc.communicate(timeout=15)
                if proc.returncode or "Parked multi-poll real read/write readiness: PASS" not in out:
                    raise RuntimeError(f"{binary}: fibers={fibers} workers={workers}: {out}\n{err}")
                print(f"{binary}: fibers={fibers} workers={workers}: {out.strip()}")
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.communicate()
        finally:
            parent.close()
            child.close()
