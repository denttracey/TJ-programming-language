from contextlib import closing
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import time

client, group = sys.argv[1:3]


def run(*args, env=None):
    completed = subprocess.run([client, *map(str, args)], text=True, capture_output=True, env=env)
    if completed.returncode:
        raise AssertionError((args, completed.returncode, completed.stdout, completed.stderr))
    return completed.stdout.splitlines()


def verify(db):
    assert db.execute("PRAGMA integrity_check").fetchone() == ("ok",)


def seed(path, v="old"):
    with closing(sqlite3.connect(path)) as db:
        db.execute("CREATE TABLE items(id INTEGER PRIMARY KEY, v TEXT)")
        db.execute("INSERT INTO items VALUES(1,?)", (v,))
        db.commit()


def file_geometry(root):
    for size in (512, 1024, 2048, 4096, 8192, 16384, 32768, 65536):
        path = root / f"wal-{size}.db"
        with closing(sqlite3.connect(path)) as db:
            db.execute(f"PRAGMA page_size={size}")
            db.execute("CREATE TABLE items(id INTEGER PRIMARY KEY, v TEXT)")
            assert db.execute("PRAGMA journal_mode=wal").fetchone() == ("wal",)
            db.execute("INSERT INTO items VALUES (1,'sqlite')")
            db.commit()
            assert run(path, "PRAGMA page_size", "BEGIN; UPDATE items SET v='tj' WHERE id=1; COMMIT",
                       "SELECT v FROM items") == [str(size), "tj"]
            assert db.execute("SELECT v FROM items").fetchone() == ("tj",)
            verify(db)
            assert db.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()[0] == 0
        assert run(path, "PRAGMA journal_mode=delete", "PRAGMA user_version=41", "PRAGMA application_id=23",
                   "PRAGMA user_version", "PRAGMA journal_mode=WAL") == ["delete", "41", "wal"]
        with closing(sqlite3.connect(path)) as db:
            assert db.execute("PRAGMA application_id").fetchone() == (23,)
            assert db.execute("PRAGMA journal_mode").fetchone() == ("wal",)
            verify(db)
        print(f"WAL page size {size}, upstream reads, checkpoint and round-trip mode changes: PASS")


def rowidless_utf16(root):
    for encoding, mode in (("UTF-16le", "delete"), ("UTF-16be", "wal")):
        path = root / f"{encoding}.db"
        with closing(sqlite3.connect(path)) as db:
            db.execute(f"PRAGMA encoding='{encoding}'")
            db.execute("CREATE TABLE items(a TEXT, b INTEGER, v TEXT, PRIMARY KEY(a,b DESC)) WITHOUT ROWID")
            db.execute("CREATE INDEX by_value ON items(v)")
            if mode == "wal":
                db.execute("PRAGMA journal_mode=wal")
            db.executemany("INSERT INTO items VALUES(?,?,?)", [("é", 9, "漢字"), ("é", 2, "🐝"), ("Ω", 1, "été")])
            db.commit()
            assert run(path, "PRAGMA encoding", "SELECT a,b,v FROM items WHERE b=9",
                       "!SELECT rowid FROM items", "!INSERT INTO items VALUES('é',9,'duplicate')",
                       "INSERT INTO items VALUES('花',8,'żółć')", "UPDATE items SET v='🐞' WHERE b=2") == [
                encoding, "é|9|漢字"]
            assert db.execute("SELECT a,b,v FROM items WHERE b>1 ORDER BY b").fetchall() == [
                ("é", 2, "🐞"), ("花", 8, "żółć"), ("é", 9, "漢字")]
            verify(db)
        print(f"{encoding} {mode}, WITHOUT ROWID compound keys and indexes: PASS")


    path = root / "without-rowid-large.db"
    with closing(sqlite3.connect(path)) as db:
        db.execute("PRAGMA page_size=512")
        db.execute("CREATE TABLE items(a INT,b INT,v BLOB,PRIMARY KEY(a,b DESC)) WITHOUT ROWID")
        db.execute("CREATE INDEX by_value ON items(v)")
        db.executemany("INSERT INTO items VALUES(?,?,?)", [(n % 17, n, bytes([n % 256]) * 800)
                                                           for n in range(200)])
        db.commit()
        assert db.execute("PRAGMA page_count").fetchone()[0] > 100
        assert run(path, "SELECT b,length(v) FROM items WHERE a=0 AND b>99 ORDER BY b",
                   "UPDATE items SET v=x'12' WHERE b=102", "DELETE FROM items WHERE b=119",
                   "INSERT INTO items VALUES(0,204,x'34')") == ["102|800", "119|800",
                                                               "136|800", "153|800", "170|800", "187|800"]
        verify(db)
        assert db.execute("SELECT b,hex(v) FROM items WHERE a=0 AND b IN (102,119,204) ORDER BY b").fetchall() == [
            (102, "12"), (204, "34")]
    print("WITHOUT ROWID interior cells, overflow and SQL edits: PASS")


def virtuals(root):
    queries = [
        ("SELECT key,value FROM json_each('{items:[1,0x10,''tj'',],}', '$.items') ORDER BY key",
         ["0|1", "1|16", "2|tj"]),
        ("SELECT key,value FROM json_each(x'9c576974656d732b1337', '$.items')", ["0|7"]),
        ("SELECT key,value FROM json_each('{\"items\":[4,5]}', '$.items[#-1]')", ["(null)|5"]),
    ]
    for sql, expected in queries:
        assert run(":memory:", sql) == expected
    document = '{"array":[1,true,null,"été"],"other":7.5}'
    sql_document = "'" + document + "'"
    encoded, extracted, kind, length = run(
        ":memory:",
        f"SELECT hex(jsonb({sql_document})),json_extract({sql_document},'$.array[3]'),"
        f"json_type({sql_document},'$.other'),json_array_length({sql_document},'$.array')",
    )[0].split("|")
    assert (extracted, kind, length) == ("été", "real", "4")
    assert run(":memory:", f"SELECT json(x'{encoded}')") == [document]
    with closing(sqlite3.connect(":memory:")) as upstream:
        try:
            upstream.execute("SELECT jsonb('null')").fetchone()
        except sqlite3.OperationalError as error:
            if "no such function" not in str(error):
                raise
            print("Upstream SQLite JSONB support unavailable")
        else:
            assert upstream.execute("SELECT json(?)", (bytes.fromhex(encoded),)).fetchone() == (document,)
            assert upstream.execute("SELECT json_valid(?,8)", (bytes.fromhex(encoded),)).fetchone() == (1,)
            print("Upstream accepts TJ JSONB output: PASS")
    run(":memory:", "!SELECT * FROM json_each('[1 2]')", "!SELECT * FROM json_each('[,]')")
    path = root / "modules.db"
    with closing(sqlite3.connect(path)) as db:
        try:
            db.execute("CREATE VIRTUAL TABLE geo USING rtree(id,x1,x2,y1,y2)")
        except sqlite3.OperationalError as error:
            if "no such module" not in str(error):
                raise
            print("R-Tree oracle unavailable")
        else:
            db.executemany("INSERT INTO geo VALUES(?,?,?,?,?)",
                           [(i, i+0.25, i+1.5, -i, -i+1) for i in range(1, 150)])
            db.commit()
            assert run(path, "SELECT id,x1,x2 FROM geo WHERE id=50") == ["50|50.25|51.5"]
            print("External multi-node R-Tree: PASS")
    path = root / "fts.db"
    with closing(sqlite3.connect(path)) as db:
        try:
            db.execute("CREATE VIRTUAL TABLE docs USING fts5(body)")
        except sqlite3.OperationalError as error:
            if "no such module" not in str(error):
                raise
            print("FTS5 oracle unavailable")
        else:
            db.executemany("INSERT INTO docs VALUES(?)", [("black beetle",), ("green bug",), ("beetles can fly",)])
            db.commit()
            assert run(path, "SELECT body FROM docs WHERE body MATCH 'beet*' ORDER BY body") == [
                "beetles can fly", "black beetle"]
            print("External FTS5 content and prefix matching: PASS")
    print("JSON5, JSONB and rooted JSON table paths: PASS")


def attach(root):
    main, aux = root / "main.db", root / "attached.db"
    seed(main, "main")
    seed(aux, "aux")
    sql = f"ATTACH DATABASE '{aux}' AS aux"
    assert run(main, sql, "PRAGMA database_list", "PRAGMA aux.journal_mode",
               "SELECT m.v,a.v FROM main.items m JOIN aux.items a ON m.id=a.id",
               "BEGIN; UPDATE items SET v='main-tj'; UPDATE aux.items SET v='aux-tj'; COMMIT",
               "DETACH DATABASE aux", "!SELECT v FROM aux.items") == [
        f"0|main|{main}", f"2|aux|{aux}", "delete", "main|aux"]
    assert run(main, sql, "SAVEPOINT s; UPDATE main.items SET v='wrong';"
               "UPDATE aux.items SET v='wrong'; ROLLBACK TO s; RELEASE s") == []
    for path, expected in ((main, "main-tj"), (aux, "aux-tj")):
        with closing(sqlite3.connect(path)) as db:
            verify(db)
            assert db.execute("SELECT v FROM items").fetchone() == (expected,)
    print("Attached reads, savepoints and two-file SQL commit: PASS")


def crash_group(root):
    for mode, expected in (("prepare", "old"), ("commit", "new")):
        for oracle in ("sqlite", "tj"):
            paths = [root / f"group-{mode}-{oracle}-{i}.db" for i in range(2)]
            for path in paths:
                seed(path)
            with subprocess.Popen([group, mode, *paths], stdout=subprocess.DEVNULL, stderr=subprocess.PIPE) as work:
                marker = Path(str(paths[0]) + ".prepared")
                try:
                    deadline = time.monotonic() + 20
                    while not marker.exists() and work.poll() is None and time.monotonic() < deadline:
                        time.sleep(.01)
                    if not marker.exists():
                        if work.poll() is None:
                            work.kill()
                        raise AssertionError(work.communicate()[1].decode())
                finally:
                    if work.poll() is None:
                        work.kill()
                    work.wait(timeout=5)
            for path in paths:
                if oracle == "tj":
                    assert run(path, "SELECT v FROM items") == [expected]
                with closing(sqlite3.connect(path)) as db:
                    verify(db)
                    actual = db.execute("SELECT v FROM items").fetchone()
                    assert actual == (expected,), (mode, oracle, path, actual)
    print("SQLite and TJ recover both participants at both sides of the commit point: PASS")


with tempfile.TemporaryDirectory(prefix="tj-r46-files.") as temporary:
    root = Path(temporary).resolve()
    file_geometry(root)
    rowidless_utf16(root)
    virtuals(root)
    attach(root)
    crash_group(root)
    for stress in ("0", "1"):
        env = dict(os.environ, TJ_GC_STRESS_EVERY=stress)
        source, dest = root / f"callbacks-{stress}.db", root / f"backup-{stress}.db"
        assert run("--callbacks", source, dest, env=env) == [
            "12|c", "13|b", "11|a", "20", "30", "1|a", "2|c", "3|b"]
        with closing(sqlite3.connect(dest)) as db:
            verify(db)
            assert db.execute("SELECT id,v FROM items ORDER BY id").fetchall() == [(1, "a"), (2, "c"), (3, "b")]
        print(f"C scalars, collation, virtual module, hooks and backup, GC stress={stress}: PASS")
