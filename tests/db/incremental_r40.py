#!/usr/bin/env python3
"""Check sparse shared plans against SQLite, including bulk fallbacks."""
from pathlib import Path
import random
import sqlite3
import subprocess
import sys
import tempfile

exe = sys.argv[1]
rng = random.Random(40)
with tempfile.TemporaryDirectory() as tmp:
    db = str(Path(tmp) / "plans.db")
    c = sqlite3.connect(db, isolation_level=None)
    c.execute("pragma journal_mode=wal")
    c.execute("pragma wal_autocheckpoint=0")
    c.execute("create table players(id integer primary key,name text)")
    c.execute("begin")
    c.executemany("insert into players values (?,?)", [(i, "v00000000") for i in range(1, 1001)])
    c.execute("commit")
    cookie = c.execute("pragma schema_version").fetchone()[0]
    expected = dict(c.execute("select id,name from players"))
    wal = Path(db + "-wal")
    def run(mode, *args):
        subprocess.run([exe, mode, db, *map(str, args)], check=True, capture_output=True, text=True)
    for step in range(60):
        if step % 3 == 0:
            key = rng.choice(sorted(k for k, v in expected.items() if len(v) == 9))
            cookie = c.execute("pragma schema_version").fetchone()[0]
            value = f"v{step + 1:08d}"
            before = wal.stat().st_size
            run("update", key, value)
            expected[key] = value
            assert wal.stat().st_size - before == 2 * 4120, (step, wal.stat().st_size-before, c.execute("pragma schema_version").fetchone())
            assert c.execute("pragma schema_version").fetchone()[0] == cookie
        elif step % 3 == 1:
            key = 1001 + step
            run("write", key)
            expected[key] = "tj"
        else:
            key = rng.choice(sorted(expected))
            run("delete", key)
            del expected[key]
        assert dict(c.execute("select id,name from players")) == expected
        assert c.execute("pragma integrity_check").fetchone() == ("ok",)
    c.execute("create index by_name on players(name)")
    key = min(expected)
    run("update", key, "indexed-value")
    expected[key] = "indexed-value"
    assert dict(c.execute("select id,name from players indexed by by_name")) == expected
    assert c.execute("pragma integrity_check").fetchone() == ("ok",)
    c.close()
    print("Sparse updates, structural edits and indexed fallback: PASS")
