#!/usr/bin/env python3
"""Cross-process tests using Python's SQLite as an independent oracle."""
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time

exe = sys.argv[1]

def run(mode, db, *args, ok=True):
    r = subprocess.run([exe, mode, str(db), *map(str, args)], capture_output=True, text=True, timeout=60)
    if (r.returncode == 0) != ok:
        raise AssertionError((mode, r.returncode, r.stdout, r.stderr))
    return r.stdout.strip(), r.stderr

def barrier(db, root):
    ready, release = root / "ready", root / "release"
    for p in (ready, release):
        p.unlink(missing_ok=True)
    proc = subprocess.Popen([exe, "hold", str(db), "30", str(ready), str(release)],
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    for _ in range(600):
        if ready.exists():
            return proc, release
        if proc.poll() is not None:
            raise AssertionError(proc.communicate())
        time.sleep(.05)
    proc.kill()
    raise AssertionError("barrier timeout")

with tempfile.TemporaryDirectory() as tmp:
    root = Path(tmp)
    db = root / "live.db"
    writer = sqlite3.connect(db, timeout=0, isolation_level=None)
    assert writer.execute("pragma journal_mode=wal").fetchone() == ("wal",)
    writer.execute("pragma wal_autocheckpoint=0")
    writer.execute("create table players(id integer primary key, name text)")
    writer.execute("create index idx_name on players(name)")
    writer.execute("insert into players values (1,'one')")
    reader = sqlite3.connect(db, timeout=0, isolation_level=None)
    reader.execute("begin")
    assert reader.execute("select count(*) from players").fetchone() == (1,)
    assert run("write", db, 2)[0] == "Shared commit complete"
    assert reader.execute("select count(*) from players").fetchone() == (1,)
    assert writer.execute("select name from players indexed by idx_name where name='tj'").fetchall() == [("tj",)]
    assert run("read", db)[0] == "2"
    assert "active readers" in run("checkpoint", db, ok=False)[1]
    print("SQLite reader snapshot during TJ commit: PASS")

    writer.execute("begin immediate")
    try:
        assert "writer is busy" in run("write", db, 3, ok=False)[1]
    finally:
        writer.execute("rollback")
    proc, release = barrier(db, root)
    try:
        writer.execute("insert into players values (4,'external')")
        release.touch()
        out, err = proc.communicate(timeout=60)
        assert proc.returncode != 0 and "snapshot conflict" in err, (out, err)
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
    print("Writer contention and stale transaction conflict: PASS")

    reader.execute("rollback")
    reader.close()
    # Kill a separate process while it owns the WAL write lock and has
    # written only a partial frame beyond the committed end mark.
    marker = root / "torn-ready"
    crash_writer = subprocess.Popen([sys.executable, "-c", """
import fcntl,os,sys,time
db,marker=sys.argv[1:]
shm=os.open(db+"-shm",os.O_RDWR)
fcntl.lockf(shm,fcntl.LOCK_EX|fcntl.LOCK_NB,1,120)
mx=int.from_bytes(os.pread(shm,4,16),sys.byteorder)
wal=os.open(db+"-wal",os.O_RDWR)
os.ftruncate(wal,32+mx*4120)
os.pwrite(wal,b"partial frame",32+mx*4120)
os.fsync(wal)
open(marker,"w").close()
time.sleep(60)
""", str(db), str(marker)])
    try:
        for _ in range(600):
            if marker.exists():
                break
            if crash_writer.poll() is not None:
                raise AssertionError("crash writer failed")
            time.sleep(.05)
        else:
            raise AssertionError("crash writer timeout")
        assert "writer is busy" in run("write", db, 31, ok=False)[1]
    finally:
        crash_writer.kill()
        crash_writer.wait()
    for n in range(5, 15):
        run("write", db, n)
    writer.execute("insert into players values (20,'after-tj')")
    assert writer.execute("pragma integrity_check").fetchone() == ("ok",)
    assert run("read", db)[0] == "14"
    assert run("checkpoint", db)[0] == "Checkpoint complete"
    assert writer.execute("pragma integrity_check").fetchone() == ("ok",)
    assert writer.execute("pragma wal_checkpoint(truncate)").fetchone()[0] == 0
    assert run("read", db)[0] == "14"
    writer.execute("insert into players values (21,'after-reset')")
    run("write", db, 22)
    assert run("read", db)[0] == "16"
    assert writer.execute("pragma integrity_check").fetchone() == ("ok",)
    writer.close()
    # The offline path is safe only after all SQLite connections close.
    run("offline", db)
    with sqlite3.connect(db) as check:
        assert check.execute("pragma integrity_check").fetchone() == ("ok",)
        assert check.execute("select count(*) from players").fetchone() == (16,)
    print("Bidirectional writes, torn live tail, index integrity and checkpoint/truncate: PASS")

    # Recover a committed WAL after an unclean exit, including a torn tail.
    crash = root / "crash.db"
    subprocess.run([sys.executable, "-c", """
import sqlite3,os,sys
c=sqlite3.connect(sys.argv[1])
c.execute('pragma journal_mode=wal')
c.execute('create table players(id integer primary key,name text)')
c.execute("insert into players values(1,'one')")
c.commit()
os._exit(0)
""", str(crash)], check=True)
    with open(str(crash) + "-wal", "ab") as f:
        f.write(b"torn tail")
    run("offline", crash)
    with sqlite3.connect(crash) as check:
        assert check.execute("pragma integrity_check").fetchone() == ("ok",)
        assert check.execute("select count(*) from players").fetchone() == (1,)
    print("Interrupted WAL recovery and torn tail: PASS")
