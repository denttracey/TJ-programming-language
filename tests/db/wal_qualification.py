#!/usr/bin/env python3
"""Crash, SQLite interoperability and lock checks for the bounded WAL pager."""
import argparse
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import tempfile
import time

p = argparse.ArgumentParser()
p.add_argument("program", help="compiled examples/sqlite_wal_test.tj")
a = p.parse_args()


def run(*args, success=True):
    r = subprocess.run([a.program, *map(str, args)], capture_output=True, text=True, timeout=120)
    if (r.returncode == 0) != success:
        raise AssertionError((args, r.returncode, r.stdout, r.stderr))
    return r.stdout


def start(mode, db, marker):
    proc = subprocess.Popen([a.program, mode, str(db), str(marker)],
                            stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    for _ in range(1200):
        if marker.exists():
            return proc
        if proc.poll() is not None:
            raise AssertionError(proc.stderr.read().decode())
        time.sleep(.05)
    proc.kill()
    proc.wait()
    raise AssertionError("marker timeout")


with tempfile.TemporaryDirectory() as d:
    root = Path(d)
    db = root / "main.db"
    run("init", db)
    assert run("read", db).strip() == "Rows: 1000"
    marker = root / "prepared"
    proc = start("prepare", db, marker)
    proc.kill()
    proc.wait()
    log = Path(str(db) + "-wal")
    assert log.stat().st_size > 32
    # A separate copy lets upstream SQLite read the committed WAL without
    # changing the database whose recovery is tested below.
    oracle = root / "oracle.db"
    shutil.copyfile(db, oracle)
    shutil.copyfile(log, str(oracle) + "-wal")
    with sqlite3.connect(oracle) as con:
        assert con.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        assert con.execute("SELECT count(*) FROM players").fetchone() == (1001,)
        assert con.execute("SELECT name FROM players INDEXED BY idx_name WHERE name='committed'").fetchone() == ("committed",)
    # A torn last frame has no commit marker that can be validated.
    torn = root / "torn.db"
    shutil.copyfile(db, torn)
    shutil.copyfile(log, str(torn) + "-wal")
    with open(str(torn) + "-wal", "r+b") as f:
        f.truncate(f.seek(0, os.SEEK_END) - 100)
    assert run("read", torn).strip() == "Rows: 1000"
    invalid = root / "invalid.db"
    shutil.copyfile(db, invalid)
    invalid_log = Path(str(invalid) + "-wal")
    shutil.copyfile(log, invalid_log)
    with open(invalid_log, "r+b") as f:
        f.seek(24)
        f.write(b"\x00" * 8)
    before_main, before_log = invalid.read_bytes(), invalid_log.read_bytes()
    run("read", invalid, success=False)
    assert invalid.read_bytes() == before_main and invalid_log.read_bytes() == before_log
    damaged = root / "damaged.db"
    shutil.copyfile(db, damaged)
    shutil.copyfile(log, str(damaged) + "-wal")
    with open(damaged, "r+b") as f:
        f.write(b"\x00" * 100)
    assert run("read", damaged).strip() == "Rows: 1001"
    assert run("read", db).strip() == "Rows: 1001"
    with sqlite3.connect(db) as con:
        assert con.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        assert con.execute("SELECT count(*) FROM players").fetchone() == (1001,)
    con.close()
    print("SQLite WAL crash recovery, torn tail and upstream replay: PASS")

    holder = start("hold", db, root / "locked")
    try:
        run("read", db, success=False)
        con = sqlite3.connect(db, timeout=0)
        try:
            try:
                con.execute("SELECT count(*) FROM players").fetchone()
            except sqlite3.OperationalError as e:
                assert "locked" in str(e).lower(), str(e)
            else:
                raise AssertionError("SQLite reader acquired an exclusive lock")
        finally:
            con.close()
    finally:
        holder.kill()
        holder.wait()
    con = sqlite3.connect(db)
    try:
        con.execute("BEGIN")
        con.execute("SELECT count(*) FROM players").fetchone()
        run("read", db, success=False)
    finally:
        con.close()
    print("SQLite cross-process exclusive lock contention: PASS")

    # Recover a WAL produced by upstream SQLite after an unclean exit.
    upstream = root / "upstream.db"
    subprocess.run([os.sys.executable, "-c", """
import os, sqlite3, sys
c = sqlite3.connect(sys.argv[1])
c.execute("PRAGMA journal_mode=WAL")
c.execute("CREATE TABLE players (id INTEGER PRIMARY KEY, name TEXT)")
c.execute("CREATE INDEX idx_name ON players(name)")
c.executemany("INSERT INTO players VALUES (?,?)", [(i, "player-" + str(i % 31)) for i in range(1,1001)])
c.commit()
os._exit(0)
""", str(upstream)], check=True)
    assert Path(str(upstream) + "-wal").stat().st_size > 32
    assert run("read", upstream).strip() == "Rows: 1000"
    with sqlite3.connect(upstream) as con:
        assert con.execute("PRAGMA integrity_check").fetchone() == ("ok",)
    con.close()
    print("Upstream SQLite WAL recovery and physical index lookup: PASS")

    txdb = root / "transaction.db"
    run("init", txdb)
    assert run("mutate", txdb).strip() == "Transaction committed"
    with sqlite3.connect(txdb) as con:
        assert con.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        assert con.execute("SELECT name FROM players INDEXED BY idx_unique_id WHERE id=1").fetchone() == ("updated",)
        assert con.execute("SELECT count(*) FROM players").fetchone() == (1000,)
    con.close()
    print("SQLite indexed transactions and rollback: PASS")
