#!/usr/bin/env python3
"""Cross-engine DELETE-mode recovery, dbstat, window and SQL tests."""
from contextlib import closing
from pathlib import Path
import sqlite3
import struct
import subprocess
import sys
import tempfile
import time

EXE = sys.argv[1]
MAGIC = bytes.fromhex("d9d505f920a163d7")


def wire(row):
    fields = ["row"]
    for value in row:
        if value is None:
            fields.append("null:")
        elif isinstance(value, int):
            fields.append(f"integer:{value}")
        elif isinstance(value, float):
            fields.append("real:" + struct.pack(">d", value).hex())
        elif isinstance(value, bytes):
            fields.append("blob:" + value.hex())
        else:
            fields.append("text:" + value.encode().hex())
    return "|".join(fields)


def run(mode, path, *sql, check=True):
    result = subprocess.run([EXE, mode, str(path), *sql], capture_output=True,
                            text=True, timeout=40)
    if not check:
        return result
    assert result.returncode == 0, (sql, result.stdout, result.stderr)
    return result.stdout.splitlines()


def verify(path, sql, expected):
    with closing(sqlite3.connect(path)) as db:
        assert db.execute("PRAGMA journal_mode").fetchone() == ("delete",)
        assert db.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        assert db.execute(sql).fetchall() == expected


def crash_tj(path):
    marker = path.with_suffix(path.suffix + ".prepared")
    marker.unlink(missing_ok=True)
    child = subprocess.Popen(
        [EXE, "prepare", str(path), "DELETE FROM t", "DROP INDEX by_qty"],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        limit = time.monotonic() + 15
        while not marker.exists() and child.poll() is None and time.monotonic() < limit:
            time.sleep(.01)
        assert marker.exists() and child.poll() is None
        journal = Path(str(path) + "-journal")
        assert journal.read_bytes()[:8] == MAGIC
        with closing(sqlite3.connect(path, timeout=0)) as db:
            try:
                db.execute("SELECT * FROM t").fetchall()
            except sqlite3.OperationalError as error:
                assert "locked" in str(error)
            else:
                raise AssertionError("SQLite read bypassed the TJ exclusive lock")
    finally:
        child.kill()
        stdout, stderr = child.communicate(timeout=10)
        assert child.returncode == -9, (stdout, stderr)


with tempfile.TemporaryDirectory() as directory:
    root = Path(directory)
    path = root / "delete.db"
    run("create", path, "CREATE TABLE t (id INTEGER PRIMARY KEY, qty INT, g TEXT)",
        "INSERT INTO t VALUES (1,5,'a'), (2,5,'a'), (3,2,'a'), (4,NULL,'b'), (5,3,'b')",
        "CREATE INDEX by_qty ON t(qty)")
    with closing(sqlite3.connect(path, timeout=0, isolation_level=None)) as db:
        db.execute("BEGIN")
        db.execute("SELECT * FROM t").fetchall()
        denied = run("write", path, "DELETE FROM t", check=False)
        assert denied.returncode and "busy" in denied.stderr
        db.execute("ROLLBACK")
        db.execute("INSERT INTO t VALUES (6,0,'b')")
    run("write", path, "SAVEPOINT inner", "DELETE FROM t", "ROLLBACK TO inner", "RELEASE inner",
        "UPDATE t SET qty=7 WHERE id=6")
    q = "SELECT id,qty FROM t ORDER BY id"
    expected = [(1, 5), (2, 5), (3, 2), (4, None), (5, 3), (6, 7)]
    verify(path, q, expected)
    print("DELETE-mode writes, SQLite reader contention, savepoints and bidirectional updates: PASS")

    crash_tj(path)
    verify(path, q, expected)
    assert not Path(str(path) + "-journal").exists()
    crash_tj(path)
    assert run("read", path, "@query " + q) == [wire(row) for row in expected]
    verify(path, q, expected)
    print("Upstream SQLite and TJ both recover a hot TJ rollback journal: PASS")

    # A checksum failure must leave the database and journal bytes untouched.
    crash_tj(path)
    journal = Path(str(path) + "-journal")
    saved = journal.read_bytes()
    corrupt = bytearray(saved)
    corrupt[4096 + 4103] ^= 1
    journal.write_bytes(corrupt)
    before = path.read_bytes()
    refused = run("read", path, check=False)
    assert refused.returncode and "journal record" in refused.stderr
    assert path.read_bytes() == before and journal.read_bytes() == corrupt
    journal.write_bytes(saved)
    verify(path, q, expected)
    print("Invalid rollback checksum is rejected before replay: PASS")

    # Use SQLite's own pager to spill multiple journal sectors and terminate
    # without COMMIT or a connection close.
    spill = root / "spill.db"
    with closing(sqlite3.connect(spill)) as db:
        db.executescript("PRAGMA page_size=4096; CREATE TABLE t(id INTEGER PRIMARY KEY,payload BLOB);")
        db.executemany("INSERT INTO t VALUES (?,?)", ((n, b"a" * 4090) for n in range(1, 97)))
        db.commit()
    subprocess.run([sys.executable, "-c", """
import os, sqlite3, sys
db=sqlite3.connect(sys.argv[1])
db.executescript('PRAGMA cache_size=3; PRAGMA cache_spill=ON; PRAGMA synchronous=FULL; BEGIN IMMEDIATE;')
for i in range(1,97):
    db.execute('UPDATE t SET payload=? WHERE id=?',(b'b'*4090,i))
os._exit(0)
""", str(spill)], check=True, timeout=20)
    spill_data = Path(str(spill) + "-journal").read_bytes()
    assert spill_data.startswith(MAGIC) and spill_data.count(MAGIC) > 1
    assert run("read", spill, "@query SELECT count(*) FROM t WHERE payload=X'62'") == [wire((0,))]
    verify(spill, "SELECT count(*) FROM t WHERE substr(payload,1,1)=X'61'", [(96,)])
    print("TJ recovers upstream SQLite multi-segment rollback journal after cache spill: PASS")

    with closing(sqlite3.connect(path)) as db:
        try:
            db.execute("SELECT name FROM dbstat LIMIT 0")
        except sqlite3.OperationalError:
            upstream_dbstat = False
        else:
            upstream_dbstat = True
            db.execute("CREATE VIRTUAL TABLE pages USING dbstat(main)")
            db.commit()
    if not upstream_dbstat:
        run("write", path, "CREATE VIRTUAL TABLE pages USING dbstat(main)")
    compare = [
        "SELECT id,rank() OVER w AS place,sum(qty) FILTER (WHERE qty>2) OVER w AS total "
        "FROM t WINDOW w AS (PARTITION BY g ORDER BY qty GROUPS BETWEEN 1 PRECEDING AND CURRENT ROW) ORDER BY id",
        "SELECT id,count(*) OVER (ORDER BY qty GROUPS BETWEEN 1 FOLLOWING AND 2 FOLLOWING) AS n, "
        "first_value(id) OVER (ORDER BY qty RANGE BETWEEN CURRENT ROW AND UNBOUNDED FOLLOWING) AS f FROM t ORDER BY id",
        "SELECT id,avg(qty) FILTER(WHERE qty IS NOT NULL) OVER w AS avgq, "
        "count(*) FILTER(WHERE 0) OVER w AS empty FROM t "
        "WINDOW w AS (ORDER BY id ROWS BETWEEN 1 PRECEDING AND 1 FOLLOWING) ORDER BY id",
        "SELECT id,sum(qty) OVER (ORDER BY qty GROUPS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW "
        "EXCLUDE GROUP) AS group_out, count(*) OVER (ORDER BY qty ROWS BETWEEN UNBOUNDED PRECEDING "
        "AND UNBOUNDED FOLLOWING EXCLUDE TIES) AS ties_out, first_value(id) OVER "
        "(ORDER BY id ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING "
        "EXCLUDE CURRENT ROW) AS next_id FROM t ORDER BY id",
        "SELECT x.id,x.adjusted FROM (SELECT id,qty+2 AS adjusted FROM t WHERE id>1) AS x "
        "WHERE x.adjusted>4 ORDER BY id LIMIT 1,2",
        "SELECT count(*) FROM (SELECT id FROM t WHERE qty>=5 ORDER BY id LIMIT 2)",
        "SELECT name,path,pageno,pagetype,ncell,payload,unused,mx_payload,pgoffset,pgsize FROM pages ORDER BY pageno",
        "SELECT name,pageno,pagetype FROM dbstat ORDER BY pageno",
    ]
    eligible = compare if upstream_dbstat else compare[:-2]
    with closing(sqlite3.connect(path)) as db:
        expected = [wire(row) for sql in eligible for row in db.execute(sql)]
    actual = run("read", path, *["@query " + sql for sql in eligible])
    assert actual == expected, (actual, expected)
    if upstream_dbstat:
        # Include interior table/index pages and overflow paths in the oracle.
        overflow = root / "stat-overflow.db"
        with closing(sqlite3.connect(overflow)) as db:
            db.executescript("CREATE TABLE records(id INTEGER PRIMARY KEY,p TEXT); CREATE INDEX by_p ON records(p);")
            db.executemany("INSERT INTO records VALUES (?,?)", ((i, str(i) * 2000) for i in range(30)))
            db.commit()
            sql = compare[-2].replace("FROM pages", "FROM dbstat")
            expected = [wire(row) for row in db.execute(sql)]
        assert len(expected) > 30 and run("read", overflow, "@query " + sql) == expected
        print("dbstat table, index, and overflow pages match upstream SQLite: PASS")
    else:
        assert run("read", path, "@query SELECT name FROM pages WHERE name='t'") == [wire(("t",))]
        print("dbstat smoke test passed. Upstream SQLite was built without DBSTAT.")
    run("write", path, "DROP TABLE pages", "CREATE VIRTUAL TABLE pages USING dbstat(main)",
        "@reject INSERT INTO pages VALUES ('invalid')")
    verify(path, "SELECT type,rootpage FROM sqlite_schema WHERE name='pages'", [("table", 0)])
    # The upstream build need not bundle the optional generate_series module.
    with closing(sqlite3.connect(path)) as db:
        expected = [wire(row) for row in db.execute(
            "WITH RECURSIVE s(x) AS (VALUES(8) UNION ALL SELECT x-3 FROM s WHERE x-3>=-2) SELECT x FROM s")]
    assert run("read", path, "@query SELECT s.value FROM generate_series(8,-2,-3) AS s") == expected
    print("Window frames, named windows, FILTER, derived tables, LIMIT and virtual table SQL: PASS")
