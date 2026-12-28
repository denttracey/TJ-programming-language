#!/usr/bin/env python3
"""Exercise detached snapshots, conflict detection and page-delta commits."""
import os
import shutil
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import time

program = sys.argv[1]

def run(mode, path):
    return subprocess.check_output([program, mode, str(path)], text=True, timeout=180).strip()

with tempfile.TemporaryDirectory() as directory:
    root = Path(directory)
    pending = root / "pending.db"
    result = subprocess.check_output([program, "patch", str(pending), "leave"], text=True, timeout=180)
    assert result.strip() == "WAL bytes: 8272"
    oracle = root / "oracle.db"
    shutil.copyfile(pending, oracle)
    shutil.copyfile(str(pending) + "-wal", str(oracle) + "-wal")
    con = sqlite3.connect(oracle)
    try:
        assert con.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        assert con.execute("SELECT label FROM details WHERE id=100").fetchone() == ("bbbb",)
    finally:
        con.close()
    assert run("delta", pending) == "WAL bytes: 4152"
    db = root / "test.db"
    assert run("patch", db) == "WAL bytes: 8272"
    assert run("delta", db) == "WAL bytes: 4152"
    ready, go = root / "ready", root / "go"
    proc = subprocess.Popen([program, "hold", str(db), str(ready), str(go)],
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        deadline = time.monotonic() + 60
        while not ready.exists():
            if proc.poll() is not None:
                raise AssertionError(proc.communicate())
            if time.monotonic() > deadline:
                raise TimeoutError("reader barrier")
            time.sleep(.02)
        assert run("write", db) == "Detached commit: PASS"
        go.write_text("go")
        out, err = proc.communicate(timeout=60)
        assert proc.returncode == 0 and out.strip() == "Stable snapshot and conflict: PASS", (out, err)
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
    con = sqlite3.connect(db)
    try:
        assert con.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        assert con.execute("SELECT label FROM details WHERE id IN (1,2,100) ORDER BY id").fetchall() == [
            ("aaaa",), ("dddd",), ("bbbb",)]
    finally:
        con.close()
    print("SQLite direct leaf update and sparse WAL: PASS")
    print("Detached snapshot, concurrent commit and conflict: PASS")
