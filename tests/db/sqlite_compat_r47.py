from contextlib import closing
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


def integrity(db):
    assert db.execute("PRAGMA integrity_check").fetchone() == ("ok",)


def fts(root):
    path = root / "search.db"
    insert = "INSERT INTO docs(rowid,title,body) VALUES " + ",".join(
        f"({i},'shared title {i:06d}','body token{i:06d}')" for i in range(1, 500))
    assert run(path, "CREATE VIRTUAL TABLE docs USING fts5(title,body)", insert,
               "BEGIN; UPDATE docs SET rowid=501,title='new entry' WHERE rowid=10;"
               "DELETE FROM docs WHERE rowid=17; COMMIT",
               "SAVEPOINT p; DELETE FROM docs; ROLLBACK TO p; RELEASE p",
               "SELECT rowid FROM docs WHERE docs MATCH 'new body' ORDER BY rowid",
               "!UPDATE docs SET rowid=1 WHERE rowid=501",
               "!DELETE FROM docs_data", "SELECT count(*) FROM docs") == ["501", "498"]
    with closing(sqlite3.connect(path)) as db:
        try:
            assert db.execute("SELECT rowid FROM docs WHERE docs MATCH 'new body'").fetchall() == [(501,)]
        except sqlite3.OperationalError as error:
            if "no such module" not in str(error):
                raise
            print("Writable FTS5 exercised in TJ. Upstream FTS5 module unavailable.")
            return
        assert db.execute("SELECT count(*) FROM docs_idx").fetchone()[0] > 1
        queries = (
            "'\"new entry\"'",
            "'(new AND entry) OR title NOT token000001'",
            "'body NOT (title OR token000003)'",
            "'\"shared title\" AND token0001*'",
        )
        for query in queries:
            sql = f"SELECT rowid FROM docs WHERE docs MATCH {query} ORDER BY rowid"
            assert run(path, sql) == [str(row[0]) for row in db.execute(sql)]
        db.execute("INSERT INTO docs(docs,rank) VALUES('integrity-check',1)")
        db.execute("UPDATE docs SET body='native sqlite' WHERE rowid=501")
        db.execute("INSERT INTO docs(title,body) VALUES('extra','sqlite')")
        db.commit()
        integrity(db)
    assert run(path, "SELECT rowid FROM docs WHERE body MATCH 'native'") == ["501"]
    assert run(path, "PRAGMA journal_mode=wal", "DELETE FROM docs WHERE body MATCH 'native'") == ["wal"]
    with closing(sqlite3.connect(path)) as db:
        assert db.execute("SELECT rowid FROM docs WHERE docs MATCH 'native'").fetchall() == []
        db.execute("INSERT INTO docs(docs,rank) VALUES('integrity-check',1)")
    run(path, "DROP TABLE docs")
    with closing(sqlite3.connect(path)) as db:
        assert db.execute("SELECT count(*) FROM sqlite_schema WHERE name LIKE 'docs%'").fetchone() == (0,)
    print("Writable FTS5 segments, savepoints, bidirectional edits and index integrity: PASS")


def rtree(root):
    for module in ("rtree", "rtree_i32"):
        path = root / f"{module}.db"
        insert = "INSERT INTO geo VALUES " + ",".join(
            f"({i},{i}.1,{i}.8,{-i},0,'item {i}')" for i in range(1, 161))
        prefix = []
        if module == "rtree_i32":
            prefix.append("PRAGMA journal_mode=wal")
        assert run(path, *prefix, f"CREATE VIRTUAL TABLE geo USING {module}(id,x0,x1,y0,y1,+label TEXT)",
                   insert, "UPDATE geo SET id=202,y1=1.3,label='renamed' WHERE id=151",
                   "DELETE FROM geo WHERE id=19", "!INSERT INTO geo VALUES (300,2,1,0,0,NULL)",
                   "!UPDATE geo_node SET data=x'00' WHERE nodeno=1",
                   "SELECT id FROM geo WHERE id>=160 ORDER BY id") == (["wal"] if prefix else []) + ["160", "202"]
        with closing(sqlite3.connect(path)) as db:
            try:
                assert db.execute("SELECT rtreecheck('geo'),count(*) FROM geo").fetchone() == ("ok", 159)
            except sqlite3.OperationalError as error:
                if "no such module" not in str(error) and "no such function" not in str(error):
                    raise
                print(f"Writable {module} exercised in TJ. Upstream R-Tree module unavailable.")
                continue
            assert db.execute("SELECT label FROM geo WHERE x1>=150 AND y1>0").fetchone() == ("renamed",)
            db.execute("UPDATE geo SET y1=5 WHERE id=202")
            db.commit()
            assert run(path, "SELECT id FROM geo WHERE y1>=5") == ["202"]
            integrity(db)
        print(f"Writable {module}, multi-node shadow integrity and bidirectional updates: PASS")


def compare_pages(source, destination):
    original, copy = bytearray(source.read_bytes()), bytearray(destination.read_bytes())
    assert len(original) == len(copy)
    assert original[16:18] == copy[16:18]
    for start, count in ((18, 2), (24, 4), (40, 4), (92, 4)):
        original[start:start + count] = copy[start:start + count]
    assert original == copy


def backups(root):
    source = root / "source.db"
    destination = root / "copy.db"
    with closing(sqlite3.connect(source)) as db:
        db.executescript("PRAGMA page_size=1024; PRAGMA auto_vacuum=FULL;"
                         "PRAGMA user_version=46; PRAGMA application_id=713;"
                         "CREATE TABLE inventory(id INTEGER PRIMARY KEY, body BLOB, "
                         "width INT GENERATED ALWAYS AS(length(body)) STORED);"
                         "CREATE INDEX by_expr ON inventory(width+1);")
        db.executemany("INSERT INTO inventory(id,body) VALUES(?,?)",
                       [(n, bytes([n]) * (1000 + n)) for n in range(1, 36)])
        db.commit()
    run(destination, "CREATE TABLE placeholder(id INTEGER PRIMARY KEY)", "INSERT INTO placeholder VALUES(7)")
    before = destination.read_bytes()
    run("--backup-abort", source, destination)
    assert destination.read_bytes() == before
    run("--backup", source, destination)
    compare_pages(source, destination)
    with closing(sqlite3.connect(destination)) as db:
        integrity(db)
        assert db.execute("PRAGMA user_version").fetchone() == (46,)
        assert db.execute("PRAGMA auto_vacuum").fetchone() == (1,)
        assert db.execute("SELECT count(*) FROM inventory WHERE width+1>1030").fetchone() == (6,)
    print("Physical DELETE backup, geometry change, opaque schema, metadata and cancellation: PASS")

    wal_source = root / "src-wal.db"
    wal_destination = root / "dst-wal.db"
    with closing(sqlite3.connect(wal_source)) as upstream:
        upstream.executescript("CREATE TABLE items(id INTEGER PRIMARY KEY,v BLOB);"
                               "PRAGMA journal_mode=WAL; PRAGMA wal_autocheckpoint=0;")
        upstream.executemany("INSERT INTO items VALUES(?,?)", [(n, bytes(4000 + n)) for n in range(1, 25)])
        upstream.commit()
        run(wal_destination, "CREATE TABLE old(id INTEGER PRIMARY KEY)", "PRAGMA journal_mode=wal")
        wal_to_delete = root / "wal-to-delete.db"
        run("--backup", wal_source, wal_to_delete)
        run("--backup", wal_source, wal_destination)
        with closing(sqlite3.connect(wal_destination)) as copy:
            assert copy.execute("SELECT count(*) FROM items").fetchone() == (24,)
            assert copy.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()[0] == 0
            assert upstream.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()[0] == 0
            compare_pages(wal_source, wal_destination)
            compare_pages(wal_source, wal_to_delete)
            integrity(copy)
        run("--backup-readonly", source, wal_destination)
    print("Physical WAL snapshot, exact pages after checkpoint and geometry mismatch rejection: PASS")


def sql_extensions(root):
    path = root / "sql.db"
    statements = (
        "CREATE TABLE x(id INTEGER PRIMARY KEY, label TEXT DEFAULT ('none'), qty REAL NOT NULL)",
        "CREATE TABLE y(id INTEGER PRIMARY KEY, label TEXT)",
        "CREATE INDEX ix_x ON x(qty)",
        "INSERT INTO x VALUES(1,'a',2.25),(2,'b',4.5),(3,'c',6.75)",
        "INSERT INTO y VALUES(2,'b'),(4,'d')",
    )
    queries = (
        "PRAGMA table_xinfo(x)",
        "PRAGMA index_info(ix_x)",
        "SELECT x.id AS xi,y.id AS yi FROM x FULL OUTER JOIN y ON x.id=y.id ORDER BY xi,yi",
        "SELECT count(*) FROM x CROSS JOIN y",
        "SELECT count(*) FILTER(WHERE qty>3), sum(qty+0.25), group_concat(label, ':') FROM x",
        "SELECT id FROM x WHERE label IS DISTINCT FROM 'b' ORDER BY id",
    )
    rows = run(path, *statements, *queries)
    with closing(sqlite3.connect(path)) as db:
        expected = []
        for query in queries:
            for row in db.execute(query):
                expected.append("|".join("(null)" if value is None else str(value) for value in row))
    assert rows == expected, (rows, expected)
    print("Schema PRAGMAs, outer and cross joins, numeric expressions and aggregate FILTER: PASS")
    for stress in (0, 1):
        assert run("--extensions", gc=stress) == [
            "a|28", "b|6", "0", "7", "1|2", "2|6", "3|12", "4|1", "5|4",
        ]
        print(f"C aggregate and moving-window callbacks with inverse and final, GC stress={stress}: PASS")


with tempfile.TemporaryDirectory(prefix="tj-r47-files.") as temporary:
    root = Path(temporary).resolve()
    fts(root)
    rtree(root)
    backups(root)
    sql_extensions(root)
