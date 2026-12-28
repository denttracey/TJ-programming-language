#!/usr/bin/env python3
"""Cross-process WAL interoperability, segment boundaries and crash injection."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import os
import sqlite3
import struct
import subprocess
import sys
import tempfile
import time

exe = sys.argv[1]

def call(mode, db, *args, check=True):
    return subprocess.run([exe, mode, str(db), *map(str, args)],
                          capture_output=True, text=True, timeout=60, check=check)

# POSIX record locks can be dropped by closing any descriptor for the inode.
# Keep inspection descriptors open until SQLite connections have closed.
shm_fds = {}
def mx(db):
    path = str(db) + "-shm"
    if path not in shm_fds:
        shm_fds[path] = os.open(path, os.O_RDONLY)
    return struct.unpack("=I", os.pread(shm_fds[path], 4, 16))[0]

def retry(mode, db, *args):
    for attempt in range(300):
        r = call(mode, db, *args, check=False)
        if r.returncode == 0:
            return r.stdout
        if not any(s in r.stderr.lower() for s in
                   ("busy", "conflict", "changed", "checksum", "changing", "uninitialized", "salt mismatch", "active readers")):
            raise AssertionError(r.stderr)
        time.sleep(min(.001 * (attempt + 1), .025))
    raise AssertionError((mode, r.stderr))

with tempfile.TemporaryDirectory() as tmp:
    root = Path(tmp)
    db = root / "native.db"
    call("init", db)
    assert call("read", db).stdout.strip() == "1"
    call("write", db, 2)
    anchor = sqlite3.connect(db, isolation_level=None, timeout=5)
    anchor.execute("pragma wal_autocheckpoint=0")
    assert anchor.execute("select count(*) from players").fetchone() == (2,)
    call("truncate", db)
    assert Path(str(db) + "-wal").stat().st_size == 0
    call("write", db, 3)
    anchor.execute("insert into players values (4,'sqlite')")
    assert anchor.execute("pragma integrity_check").fetchone() == ("ok",)
    print("TJ-only initialization and online truncate/reuse: PASS")

    # Hold an old SQLite snapshot. Truncation must leave the WAL intact.
    reader = sqlite3.connect(db, isolation_level=None)
    reader.execute("begin")
    assert reader.execute("select count(*) from players").fetchone() == (4,)
    call("write", db, 5)
    before = Path(str(db) + "-wal").stat().st_size
    assert call("truncate", db, check=False).returncode != 0
    assert Path(str(db) + "-wal").stat().st_size == before
    assert reader.execute("select count(*) from players").fetchone() == (4,)
    reader.close()
    print("Online truncate preserves active snapshots: PASS")

    def tj_writer(worker):
        for n in range(15):
            retry("write", db, 100 + worker * 15 + n)

    def sqlite_writer():
        c = sqlite3.connect(db, isolation_level=None, timeout=5)
        c.execute("pragma wal_autocheckpoint=0")
        try:
            for n in range(15):
                c.execute("insert into players values (?, 'sqlite')", (1000 + n,))
        finally:
            c.close()

    def checkpointer():
        for _ in range(12):
            retry("truncate", db)
            time.sleep(.003)

    with ThreadPoolExecutor(max_workers=5) as pool:
        jobs = [pool.submit(tj_writer, i) for i in range(3)]
        jobs += [pool.submit(sqlite_writer), pool.submit(checkpointer)]
        for job in jobs:
            job.result()
    assert anchor.execute("select count(*) from players").fetchone() == (65,)
    assert anchor.execute("pragma integrity_check").fetchone() == ("ok",)
    anchor.close()
    print("Three TJ writers, SQLite writer and online truncation stress: PASS")

    # Cross both the first 4062-frame boundary and a later 4096-frame boundary.
    large = root / "large.db"
    c = sqlite3.connect(large, isolation_level=None)
    c.execute("pragma journal_mode=wal")
    c.execute("pragma wal_autocheckpoint=0")
    c.execute("create table players(id integer primary key,name text)")
    c.execute("insert into players values (1,'one')")
    for boundary, ident in ((4062, 2), (8158, 3)):
        while mx(large) < boundary - 1:
            c.execute("update players set name=? where id=1", (str(mx(large)),))
        assert mx(large) == boundary - 1
        call("write", large, ident)
        assert mx(large) > boundary
        c.execute("update players set name=? where id=1", (str(boundary),))
        assert c.execute("pragma integrity_check").fetchone() == ("ok",)
    call("truncate", large)
    assert Path(str(large) + "-wal").stat().st_size == 0
    c.close()
    print("WAL index growth across 4062 and 8158 frames: PASS")

    # Kill a separate process after a partial frame, and during backfill.
    crash = root / "crash.db"
    call("init", crash)
    c = sqlite3.connect(crash, isolation_level=None)
    c.execute("pragma wal_autocheckpoint=0")
    c.execute("select * from players").fetchall()
    call("write", crash, 2)
    for phase in ("torn", "synced", "backfill"):
        marker = root / ("ready-" + phase)
        script = r"""
import fcntl,os,struct,sys,time
db,marker,phase=sys.argv[1:]
main=os.open(db,os.O_RDWR)
shm=os.open(db+'-shm',os.O_RDWR)
fcntl.lockf(main,fcntl.LOCK_SH|fcntl.LOCK_NB,510,1073741826)
fcntl.lockf(shm,fcntl.LOCK_SH|fcntl.LOCK_NB,1,128)
fcntl.lockf(shm,fcntl.LOCK_EX|fcntl.LOCK_NB,1,120)
wal=os.open(db+'-wal',os.O_RDWR)
mx=struct.unpack('=I',os.pread(shm,4,16))[0]
if phase=='torn':
    os.ftruncate(wal,32+mx*4120)
    os.pwrite(wal,b'partial-frame',32+mx*4120)
    os.fsync(wal)
elif phase=='synced':
    # Append a valid commit frame but stop before publishing the index.
    wh=os.pread(wal,32,0)
    h=os.pread(shm,48,0)
    order='<' if struct.unpack('>I',wh[:4])[0]==0x377f0682 else '>'
    a,b=struct.unpack('=II',h[24:32])
    frame=os.pread(wal,4120,32+(mx-1)*4120)
    assert struct.unpack('>I',frame[:4])[0]==1
    data=frame[:8]+frame[24:]
    for x,y in struct.iter_unpack(order+'II',data):
        a=(a+x+b)&0xffffffff
        b=(b+y+a)&0xffffffff
    os.ftruncate(wal,32+mx*4120)
    os.pwrite(wal,frame[:8]+wh[16:24]+struct.pack('>II',a,b)+frame[24:],32+mx*4120)
    os.fsync(wal)
else:
    for slot in range(121,128):
        fcntl.lockf(shm,fcntl.LOCK_EX|fcntl.LOCK_NB,1,slot)
    os.fsync(wal)
    frame=os.pread(wal,4120,32)
    page=struct.unpack('>I',frame[:4])[0]
    os.pwrite(main,frame[24:],(page-1)*4096)
    os.fsync(main)
open(marker,'w').close()
time.sleep(60)
"""
        proc = subprocess.Popen([sys.executable, "-c", script, str(crash), str(marker), phase])
        try:
            for _ in range(1000):
                if marker.exists():
                    break
                if proc.poll() is not None:
                    raise AssertionError("crash injector failed")
                time.sleep(.01)
            else:
                raise AssertionError("crash injector timeout")
        finally:
            proc.kill()
            proc.wait()
        assert c.execute("pragma integrity_check").fetchone() == ("ok",)
        assert call("read", crash).stdout.strip() == "2"
        if phase == "synced":
            # An independent SQLite recovery can replay the synced commit.
            copy = root / "recovery.db"
            subprocess.run([sys.executable, "-c",
                            "import shutil,sys; a,b=sys.argv[1:]; "
                            "shutil.copyfile(a,b); shutil.copyfile(a+'-wal',b+'-wal')",
                            str(crash), str(copy)], check=True)
            with sqlite3.connect(copy) as recovered:
                assert recovered.execute("pragma integrity_check").fetchone() == ("ok",)
                assert recovered.execute("select count(*) from players").fetchone() == (2,)
    # Kill TJ after the reset header is published, before WAL truncation.
    marker = root / "reset-ready"
    proc = subprocess.Popen([exe, "reset-crash", str(crash), str(marker)],
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        for _ in range(1000):
            if marker.exists():
                break
            if proc.poll() is not None:
                raise AssertionError(proc.communicate())
            time.sleep(.01)
        else:
            raise AssertionError("reset fault timeout")
    finally:
        proc.kill()
        proc.wait()
    assert c.execute("pragma integrity_check").fetchone() == ("ok",)
    assert call("read", crash).stdout.strip() == "2"
    call("write", crash, 3)
    assert c.execute("select count(*) from players").fetchone() == (3,)
    call("truncate", crash)
    c.close()
    print("Interrupted WAL append, sync, backfill and reset: PASS")

for fd in shm_fds.values():
    os.close(fd)
