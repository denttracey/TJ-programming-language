from contextlib import closing
import math
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile

CLIENT = sys.argv[1]


def run(*args, gc=0):
    result = subprocess.run([CLIENT, *map(str, args)], capture_output=True, text=True,
                            env=dict(os.environ, TJ_GC_STRESS_EVERY=str(gc)))
    if result.returncode:
        raise AssertionError((result.returncode, result.stdout, result.stderr))
    return result.stdout.splitlines()


def available(module):
    sql = "CREATE VIRTUAL TABLE v USING "
    sql += "fts5(t)" if module == "fts5" else "rtree(id,x0,x1)"
    with closing(sqlite3.connect(":memory:")) as db:
        try:
            db.execute(sql)
        except sqlite3.OperationalError as err:
            if "no such module" not in str(err):
                raise
            return False
    return True


def check_segments(db, table):
    db.execute(f"INSERT INTO {table}({table},rank) VALUES('integrity-check',1)")
    db.commit()
    assert db.execute("PRAGMA integrity_check").fetchone() == ("ok",)


def unicode_rank(root):
    path = root / "search.db"
    has_fts = available("fts5")
    for i, mode in enumerate(("unicode61", "unicode61 remove_diacritics 0",
                              "unicode61 remove_diacritics 2", "ascii")):
        table = f"ft{i}"
        run(path, f"CREATE VIRTUAL TABLE {table} USING fts5(title,body,tokenize='{mode}')",
            f"INSERT INTO {table} VALUES ('CAFÉ 東京','ὈΔΥΣΣΕΎΣ café'),"
            "('Café Cafe','Привет 你好 CAFÉ'),('Khmer','One ộ café'),('Café','ไทย தமிழ்'),"
            "('o\u0323\u0302','de\u0301ja\u0300')")
        before = {}
        if has_fts:
            with closing(sqlite3.connect(path)) as db:
                before = dict(db.execute(f"SELECT id,block FROM {table}_data WHERE id>10"))
        run(path, f"UPDATE {table} SET body='cafe déjà été' WHERE rowid=2",
            f"DELETE FROM {table} WHERE rowid=3", f"INSERT INTO {table} VALUES ('你好 café','東京')")
        sample = f"SELECT rowid FROM {table} WHERE {table} MATCH 'caf*' ORDER BY rank,rowid"
        assert run(path, sample)
        if not has_fts:
            continue
        with closing(sqlite3.connect(path)) as db:
            check_segments(db, table)
            after = dict(db.execute(f"SELECT id,block FROM {table}_data WHERE id>10"))
            assert len(after) > len(before) and all(after[k] == data for k, data in before.items())
            assert run(path, sample) == [str(row[0]) for row in db.execute(sample)]
            for query in ("cafe", "CAFÉ", '"café 東京"', "CAFÉ OR 東京", "CAFÉ NOT 東京", "caf*", "déjà", "ộ"):
                sql = (f"SELECT rowid,bm25({table},3.0,0.4) AS score,rank FROM {table} "
                       f"WHERE {table} MATCH '{query}' ORDER BY score,rowid")
                expected = db.execute(sql).fetchall()
                actual = [row.split("|") for row in run(path, sql)]
                assert len(expected) == len(actual), (mode, query, expected, actual)
                for (ident, score, rank), (tj_id, tj_score, tj_rank) in zip(expected, actual):
                    assert int(tj_id) == ident
                    assert math.isclose(float(tj_score), score, rel_tol=1e-10, abs_tol=1e-13)
                    assert math.isclose(float(tj_rank), rank, rel_tol=1e-10, abs_tol=1e-13)
    if has_fts:
        run(path, *(f"INSERT INTO ft0 VALUES('batch {n}','incremental')" for n in range(19)))
        with closing(sqlite3.connect(path)) as db:
            check_segments(db, "ft0")
            assert db.execute("SELECT count(distinct segid) FROM ft0_idx").fetchone()[0] <= 16
        print("Unicode61 modes, ASCII, weighted BM25, and preserved FTS5 segments: PASS")
    else:
        print("TJ Unicode and ranked search ran. Upstream FTS5 module unavailable.")


def incremental_spatial(root):
    path = root / "spatial.db"
    values = ",".join(f"({i},{i},{i+1},0,1,'v{i}')" for i in range(1, 270))
    run(path, "CREATE VIRTUAL TABLE g USING rtree_i32(id,x0,x1,y0,y1,+note)",
        "INSERT INTO g VALUES " + values)
    before = {}
    with closing(sqlite3.connect(path)) as db:
        before = dict(db.execute("SELECT nodeno,data FROM g_node"))
    run(path, "UPDATE g SET x1=999 WHERE id=139", "DELETE FROM g WHERE id=140",
        "INSERT INTO g VALUES(400,140,142,0,1,'insert')")
    assert run(path, "SELECT id,note FROM g WHERE x1>=999 OR id=400 ORDER BY id") == ["139|v139", "400|insert"]
    with closing(sqlite3.connect(path)) as db:
        after = dict(db.execute("SELECT nodeno,data FROM g_node"))
        assert after.keys() == before.keys()
        assert 0 < sum(before[k] != after[k] for k in before) < len(before)
        if available("rtree"):
            assert db.execute("SELECT rtreecheck('g')").fetchone() == ("ok",)
    print("R-Tree insert, update and delete preserve unaffected node ids and blobs: PASS")


def incremental_btree(root):
    path = root / "index.db"
    values = ",".join(f"({i},'key{i:05d}a','payload')" for i in range(1, 700))
    run(path, "CREATE TABLE t(id INTEGER PRIMARY KEY,tag TEXT,v TEXT)",
        "CREATE INDEX by_tag ON t(tag)", "INSERT INTO t VALUES " + values,
        "PRAGMA journal_mode=wal")
    with closing(sqlite3.connect(path)) as db:
        db.execute("PRAGMA wal_autocheckpoint=0")
        assert db.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()[0] == 0
        run(path, "UPDATE t SET tag='key00001b' WHERE id=1")
        log = Path(str(path) + "-wal")
        assert log.stat().st_size == 32 + 3 * (4096 + 24), log.stat().st_size
        assert db.execute("SELECT id FROM t INDEXED BY by_tag WHERE tag='key00001b'").fetchall() == [(1,)]
        assert db.execute("SELECT id FROM t INDEXED BY by_tag WHERE tag='key00001a'").fetchall() == []
        assert db.execute("PRAGMA integrity_check").fetchone() == ("ok",)
    print("Ordinary SQLite indexed update rewrites one table leaf and one index leaf: PASS")


def compare_pages(source, destination):
    original, copy = bytearray(source.read_bytes()), bytearray(destination.read_bytes())
    assert len(original) == len(copy)
    for start, count in ((18, 2), (24, 4), (40, 4), (92, 4)):
        original[start:start + count] = copy[start:start + count]
    assert original == copy


def memory_backups(root):
    source, destination, again = (root / part for part in ("physical.db", "copy.db", "roundtrip.db"))
    with closing(sqlite3.connect(source)) as upstream:
        upstream.executescript(
            "PRAGMA page_size=1024; PRAGMA auto_vacuum=NONE; PRAGMA user_version=48;"
            "CREATE TABLE payload(id INTEGER PRIMARY KEY, body BLOB,"
            "width INTEGER GENERATED ALWAYS AS(length(body)) STORED);"
            "CREATE INDEX by_width ON payload(width+1);")
        upstream.executemany("INSERT INTO payload(id,body) VALUES(?,?)",
                             [(n, bytes([n]) * (2000+n)) for n in range(1, 55)])
        upstream.execute("DELETE FROM payload WHERE id%2=0")
        upstream.commit()
        assert upstream.execute("PRAGMA freelist_count").fetchone()[0] > 0
    run("--memory-backups", source, destination, again)
    for path in (destination, again):
        compare_pages(source, path)
        with closing(sqlite3.connect(path)) as upstream:
            assert upstream.execute("PRAGMA integrity_check").fetchone() == ("ok",)
            assert upstream.execute("PRAGMA user_version").fetchone() == (48,)
            assert upstream.execute("SELECT count(*) FROM payload WHERE width+1>2000").fetchone() == (27,)
    print("File/memory/memory/file backup and deserialize round trips preserve physical pages: PASS")


def sql_extensions():
    queries = (
        "VALUES(substr('xé東京',2,2),substr('abcd',-2,-1),instr('é東京','京'))",
        "VALUES(trim('ååCAFÉå','å'),quote('a''b'),unicode('東京'),char(233,26481))",
        "VALUES(hex(substr(x'002f90ff',2,2)),unicode(''),quote(NULL))",
    )
    expected = []
    with closing(sqlite3.connect(":memory:")) as db:
        for sql in queries:
            for row in db.execute(sql):
                expected.append("|".join("(null)" if value is None else str(value) for value in row))
    assert run(":memory:", *queries) == expected
    for stress in (0, 1):
        run("--extensions", gc=stress)
        print(f"VALUES, Unicode SQL functions, conflict handling and C extension helpers, GC stress={stress}: PASS")


with tempfile.TemporaryDirectory(prefix="tj-r48-files.") as temporary:
    root = Path(temporary).resolve()
    unicode_rank(root)
    incremental_spatial(root)
    incremental_btree(root)
    memory_backups(root)
    sql_extensions()
