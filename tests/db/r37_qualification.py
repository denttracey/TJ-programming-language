#!/usr/bin/env python3
"""Cross-check R37 writes and live read snapshots against upstream SQLite."""
import pathlib
import random
import sqlite3
import subprocess
import sys
import tempfile
import time

program = sys.argv[1]
def run(*args):
    return subprocess.check_output([program, *map(str, args)], text=True, timeout=180).strip()

with tempfile.TemporaryDirectory() as directory:
    root = pathlib.Path(directory)
    db = root / "tree.db"
    con = sqlite3.connect(db)
    con.execute("pragma journal_mode=wal")
    con.execute("create table items (id INTEGER PRIMARY KEY, name TEXT)")
    con.commit()
    con.close()
    ids = list(range(1, 151))
    random.Random(4).shuffle(ids)
    split_seen = False
    for i in ids:
        wal = run("insert", db, i, "x" * 100)
        split_seen |= wal == "WAL bytes: 16512"
    assert split_seen
    for i in ids[::2]:
        run("delete", db, i)
    con = sqlite3.connect(db)
    assert con.execute("pragma integrity_check").fetchone() == ("ok",)
    assert [r[0] for r in con.execute("select id from items order by id")] == sorted(ids[1::2])
    con.close()
    print("Incremental inserts, splits, deletes and integrity: PASS")

    live = root / "live.db"
    writer = sqlite3.connect(live)
    writer.execute("pragma journal_mode=wal")
    writer.execute("pragma wal_autocheckpoint=0")
    writer.execute("create table items (id INTEGER PRIMARY KEY, name TEXT)")
    writer.execute("insert into items values (1,'one')")
    writer.commit()
    reader = sqlite3.connect(live)
    reader.execute("begin")
    assert reader.execute("select count(*) from items").fetchone() == (1,)
    writer.execute("insert into items values (2,'two')")
    assert run("shared", live) == "Rows: 1"
    writer.commit()
    assert run("shared", live) == "Rows: 2"
    assert reader.execute("select count(*) from items").fetchone() == (1,)
    reader.close()
    writer.close()
    print("Live SQLite WAL shared read locks and committed snapshots: PASS")
    assert run("sql") == "SQL joins and aggregates: PASS"
    aof = root / "expire.aof"
    assert run("redis", aof) == "Redis expiration persistence: PASS"
    assert b"PEXPIREAT" in aof.read_bytes()
    print("Relational SQL and Redis absolute expiry persistence: PASS")
