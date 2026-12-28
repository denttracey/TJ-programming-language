#!/usr/bin/env python3
"""SQLite oracle for pager geometry, numeric RANGE, chaining and JSON scans."""
from contextlib import closing
from pathlib import Path
import os
import sqlite3
import struct
import subprocess
import sys
import tempfile
import time

EXE, CLIENT = sys.argv[1:]


def run(mode, path, *sql):
    result = subprocess.run([EXE, mode, str(path), *sql], capture_output=True,
                            text=True, timeout=90)
    assert result.returncode == 0, (sql, result.stdout, result.stderr)
    return result.stdout.splitlines()


def wire(row):
    values = ["row"]
    for value in row:
        if value is None:
            values.append("null:")
        elif isinstance(value, int):
            values.append(f"integer:{value}")
        elif isinstance(value, float):
            values.append("real:" + struct.pack(">d", value).hex())
        elif isinstance(value, bytes):
            values.append("blob:" + value.hex())
        else:
            values.append("text:" + value.encode().hex())
    return "|".join(values)


def oracle(path, sql):
    with closing(sqlite3.connect(path)) as db:
        return [wire(row) for row in db.execute(sql)]


def crash_tj(path, size):
    marker = Path(str(path) + ".prepared")
    child = subprocess.Popen([EXE, "prepare", str(path), "DELETE FROM t"],
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        until = time.monotonic() + 20
        while not marker.exists() and time.monotonic() < until and child.poll() is None:
            time.sleep(.01)
        assert marker.exists() and child.poll() is None
        with Path(str(path) + "-journal").open("rb") as file:
            header = file.read(28)
            assert header[:8] == bytes.fromhex("d9d505f920a163d7")
            assert int.from_bytes(header[24:], "big") == size
    finally:
        child.kill()
        out, err = child.communicate(timeout=10)
        assert child.returncode == -9, (out, err)


with tempfile.TemporaryDirectory() as directory:
    root = Path(directory)
    for page_size in (512, 1024, 2048, 4096, 8192, 16384, 32768, 65536):
        path = root / f"{page_size}.db"
        with closing(sqlite3.connect(path)) as db:
            db.executescript(f"PRAGMA page_size={page_size}; CREATE TABLE t(id INTEGER PRIMARY KEY,s TEXT);"
                             " CREATE INDEX by_s ON t(s);")
            db.executemany("INSERT INTO t VALUES(?,?)", ((i, "k" * (i * 73)) for i in range(1, 20)))
            db.execute("UPDATE t SET s=? WHERE id=1", ("z" * 70000,))
            db.commit()
        run("write", path, "UPDATE t SET s='done' WHERE id=2", "INSERT INTO t VALUES (20,'tj')")
        if page_size in (512, 65536):
            crash_tj(path, page_size)
            if page_size == 65536:
                assert run("read", path, "@query SELECT count(*) FROM t") == [wire((20,))]
        with closing(sqlite3.connect(path)) as db:
            assert db.execute("PRAGMA page_size").fetchone() == (page_size,)
            assert db.execute("PRAGMA integrity_check").fetchone() == ("ok",)
            assert db.execute("SELECT count(*), min(length(s)), max(length(s)) FROM t").fetchone() == (20, 2, 70000)
        print(f"Rollback page size {page_size}, index and overflow integrity: PASS", flush=True)
    path = root / "created.db"
    run("create-512", path, "CREATE TABLE seed(id INT)", "INSERT INTO seed VALUES(42)")
    assert oracle(path, "PRAGMA page_size") == [wire((512,))]
    assert oracle(path, "SELECT id FROM seed") == [wire((42,))]

    sql_db = root / "sql.db"
    run("create", sql_db, "CREATE TABLE t(id INTEGER PRIMARY KEY,k,qty INT,g TEXT)",
        "INSERT INTO t VALUES (1,NULL,5,'b'),(2,-1,12,'a'),(3,-0.5,7,'a'),(4,1,3,'a'),"
        "(5,1,6,'a'),(6,10,1,'a'),(7,'p',2,'a'),(8,'p',7,'a'),(9,X'01',8,'b')")
    queries = [
        "SELECT id,sum(qty) OVER w AS s FROM t WINDOW w AS (ORDER BY k RANGE BETWEEN 1.5 PRECEDING AND (1+0.0) FOLLOWING) ORDER BY id",
        "SELECT id,count(*) OVER w AS n FROM t WINDOW w AS (ORDER BY k DESC RANGE BETWEEN 1.5 PRECEDING AND 0.5 FOLLOWING) ORDER BY id",
        "SELECT id,count(*) OVER w AS n FROM t WINDOW w AS (ORDER BY k RANGE BETWEEN 0.5 FOLLOWING AND 2 FOLLOWING) ORDER BY id",
        "SELECT id,sum(qty) OVER (w RANGE BETWEEN 3 PRECEDING AND CURRENT ROW) AS s "
        "FROM t WINDOW w AS (b ORDER BY k), b AS (PARTITION BY g) ORDER BY id",
        "SELECT id,count(*) OVER w AS n FROM t WINDOW w AS (ORDER BY k RANGE BETWEEN UNBOUNDED PRECEDING AND 1.5 PRECEDING) ORDER BY id",
        "SELECT CAST('  -12.8e3x' AS INTEGER), CAST('  -12.8e3x' AS REAL), CAST('12.0e1' AS NUMERIC), "
        "CAST('99999999999999999999x' AS INT), CAST('hello' AS BLOB), CAST(X'6162' AS TEXT), CAST(NULL AS TEXT)",
        "SELECT name,type,rootpage FROM sqlite_schema ORDER BY name",
        """SELECT key,value,type,atom,fullkey,path FROM json_each('{"x":[1, 2],"x":true,"a.b":null,"abc":"é"}')""",
        """SELECT key,value,type,atom,fullkey,path FROM json_tree('[{"x":1,"a.b":false},[2.5],null,"x"]')""",
    ]
    for sql in queries:
        actual = run("read", sql_db, "@query " + sql)
        expected = oracle(sql_db, sql)
        assert actual == expected, (sql, actual, expected)
    print("Numeric RANGE, named window chaining, CAST, catalog and JSON virtual tables match SQLite: PASS")

    for stress in (False, True):
        delete_db = root / f"c-delete-{stress}.db"
        wal_db = root / f"c-wal-{stress}.db"
        with closing(sqlite3.connect(delete_db)) as delete, closing(sqlite3.connect(wal_db)) as wal:
            wal.execute("PRAGMA journal_mode=WAL").fetchone()
            for db in (delete, wal):
                db.executescript("CREATE TABLE payments(id INTEGER PRIMARY KEY, amount INT); "
                                 "INSERT INTO payments VALUES (1,100),(2,200)")
            environment = dict(os.environ)
            if stress:
                environment["TJ_GC_STRESS"] = "10"
            subprocess.run([CLIENT, str(delete_db), str(wal_db)], check=True, timeout=90, env=environment)
            for db, last in ((delete, 200), (wal, 225)):
                assert db.execute("PRAGMA integrity_check").fetchone() == ("ok",)
                assert db.execute("SELECT * FROM payments ORDER BY id").fetchall() == [(1, 100), (2, last), (3, 300)]
        print(f"Upstream SQLite verifies TJ DELETE and WAL C writes, GC stress={int(stress)}: PASS", flush=True)
