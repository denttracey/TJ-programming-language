#!/usr/bin/env python3
"""Differential FTS5 and SQL checks, plus C backup and callback lifecycle."""
import math
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile

CLIENT = sys.argv[1]


def run(*args, stress=0):
    env = {**os.environ, "TJ_GC_STRESS_EVERY": str(stress)}
    return subprocess.check_output([CLIENT, *map(str, args)], env=env, text=True).splitlines()


def lines(rows):
    return ["|".join("(null)" if col is None else str(col) for col in row) for row in rows]


def fts_case(root):
    db = root / "fts.db"
    connection = sqlite3.connect(db)
    try:
        connection.execute("CREATE VIRTUAL TABLE probe USING fts5(x)")
        connection.execute("DROP TABLE probe")
    except sqlite3.OperationalError as err:
        if "no such module: fts5" not in str(err):
            raise
        connection.close()
        print("Optional upstream FTS5 oracle unavailable")
        return
    records = (
        "('NEAR one quick brown fox','one two three')",
        "('one quick dark fox','three one')",
        "('a café in Tộkyô','quick brown')",
        "('foo CAFE in Tokyo','a quick brown fox')",
        "('literal café','東京と東京')",
    )
    values = ",".join(records)
    for name, option in (
        ("words", "unicode61"),
        ("grams", "trigram"),
        ("sensitive", "trigram case_sensitive 1"),
        ("accentless", "trigram remove_diacritics 1"),
    ):
        if name == "accentless" and sqlite3.sqlite_version_info < (3, 45, 0):
            continue
        run(db, f"CREATE VIRTUAL TABLE {name} USING fts5(title,body,tokenize='{option}')",
            f"INSERT INTO {name} VALUES {values}")
        connection.execute(f"INSERT INTO {name}({name}) VALUES('integrity-check')")
        connection.commit()
        queries = {
            "words": (
                "NEAR", "NEAR(quick fox,1)", "NEAR(quick fox,0)", "NEAR(fox dark,0)",
                'NEAR("one quick" fox,1)', "NEAR(quick brown fox,0)", "^one",
                "quick + brow* + fox", "one * + quick", "title:quick", "body:quick",
                "{title body}:NEAR(quick fox,1)", "-{title}:quick",
                "title:(quick OR café)", "title:quick OR body:one", "^one + quick",
            ),
            "grams": ("afe", "QUICK", '"ck br"', "東京と", "tokyo", "TộK"),
            "sensitive": ("CAFE", "café", "QUICK", "Tokyo", "Tộk", "tộk"),
            "accentless": ("cafe", "TOKYO", "café", '"in tok"'),
        }[name]
        for query in queries:
            sql = f"SELECT rowid FROM {name} WHERE {name} MATCH '{query}' ORDER BY rowid"
            expected = lines(connection.execute(sql))
            actual = run(db, sql)
            assert actual == expected, (name, query, expected, actual)
            sql = (f"SELECT rowid, bm25({name}, 4.0, 1.0) AS score FROM {name} "
                   f"WHERE {name} MATCH '{query}' ORDER BY rowid")
            expected_scores = connection.execute(sql).fetchall()
            actual_scores = [row.split("|") for row in run(db, sql)]
            assert len(actual_scores) == len(expected_scores), (name, query)
            for (i, actual), (expected_id, expected) in zip(actual_scores, expected_scores):
                assert int(i) == expected_id and math.isclose(float(actual), expected, abs_tol=1e-13,
                                                               rel_tol=1e-10), (name, query, actual, expected)
        run(db, f"UPDATE {name} SET title='fresh Tôkyô word' WHERE rowid=2")
        connection.execute(f"INSERT INTO {name}({name}) VALUES('integrity-check')")
        connection.commit()
    connection.close()
    print("FTS5 proximity, phrases, column scopes, BM25 and writable trigram files match SQLite: PASS")


def sql_case():
    setup = (
        "CREATE TABLE a(id INT, name TEXT); CREATE TABLE b(id INT, aid INT);"
        "CREATE TABLE c(id INT, bid INT); CREATE TABLE d(id INT, flag TEXT);"
        "INSERT INTO a VALUES(1,'one'),(2,'two'),(3,'three');"
        "INSERT INTO b VALUES(10,1),(20,2),(40,4);"
        "INSERT INTO c VALUES(100,10),(101,10),(300,30),(400,40);"
        "INSERT INTO d VALUES(2,'ok'),(3,'on'),(5,'new');"
    )
    queries = (
        "SELECT a.id AS a_id, b.id AS b_id, c.id AS c_id FROM a "
        "LEFT JOIN b ON a.id=b.aid LEFT JOIN c ON b.id=c.bid ORDER BY a_id,b_id,c_id",
        "SELECT a.id AS a_id, b.id AS b_id, c.id AS c_id FROM a "
        "FULL JOIN b ON a.id=b.aid RIGHT JOIN c ON b.id=c.bid ORDER BY c_id",
        "SELECT a.id AS a_id, b.id AS b_id, c.id AS c_id FROM a,b,c "
        "WHERE a.id=b.aid AND b.id=c.bid ORDER BY c_id",
        "SELECT id, a.id AS aid, d.id AS did, upper(flag) AS label "
        "FROM a FULL JOIN d USING(id) ORDER BY id",
        "SELECT * FROM a NATURAL RIGHT OUTER JOIN d ORDER BY id",
        "SELECT a.*, d.*, c.id+1 AS adjusted FROM a JOIN d USING(id) "
        "LEFT JOIN c ON c.bid=a.id*10 ORDER BY name",
    )
    with sqlite3.connect(":memory:") as oracle:
        oracle.executescript(setup)
        for query in queries:
            expected = lines(oracle.execute(query))
            actual = run(":memory:", setup, query)
            assert expected == actual, (query, expected, actual)
    print("Chained joins, NATURAL and USING, comma joins and scalar projections match SQLite: PASS")


def start_peer(args):
    return subprocess.Popen([CLIENT, *map(str, args)], text=True,
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)


def complete_peer(peer):
    out, err = peer.communicate("\n", timeout=20)
    assert not peer.returncode, (out, err, peer.returncode)


def seed(connection, mode):
    connection.execute("PRAGMA page_size=1024")
    connection.execute(f"PRAGMA journal_mode={mode}")
    connection.execute("PRAGMA wal_autocheckpoint=0")
    connection.execute("CREATE TABLE docs(id INTEGER PRIMARY KEY,body TEXT)")
    connection.executemany("INSERT INTO docs VALUES(?,?)", [(i, "x" * 1800) for i in range(1, 21)])
    connection.commit()


def backup_cases(root):
    for mode in ("DELETE", "WAL"):
        path, copy = root / f"{mode}.db", root / f"{mode}-copy.db"
        with sqlite3.connect(path) as source, sqlite3.connect(copy, timeout=0) as destination:
            seed(source, mode)
            seed(destination, mode)
            with start_peer(["--backup", path, copy]) as peer:
                assert peer.stdout.readline() == "ready\n"
                try:
                    destination.execute("UPDATE docs SET body='unexpected writer' WHERE id=1")
                except sqlite3.OperationalError as err:
                    assert "locked" in str(err), err
                    destination.rollback()
                else:
                    raise AssertionError("backup destination did not hold the writer lock")
                source.execute("UPDATE docs SET body='changed' WHERE id=1")
                source.execute("INSERT INTO docs VALUES(21,?)", ("a" * 2800,))
                source.commit()
                complete_peer(peer)
            with sqlite3.connect(copy) as destination:
                assert destination.execute("PRAGMA integrity_check").fetchone() == ("ok",)
                assert destination.execute("SELECT id,body FROM docs ORDER BY id").fetchall() == (
                    source.execute("SELECT id,body FROM docs ORDER BY id").fetchall()
                )
            with start_peer(["--busy", path]) as peer:
                assert peer.stdout.readline() == "ready\n"
                source.execute("BEGIN IMMEDIATE")
                source.execute("UPDATE docs SET body='peer' WHERE id=1")
                complete_peer(peer)
                source.rollback()
        print(f"{mode} backup restarts after upstream commit and C busy handler retries: PASS")
    run("--memory-backup")
    print("Memory backup keeps its progress across a source-handle edit and retries SQLITE_LOCKED: PASS")


with tempfile.TemporaryDirectory(prefix="tj-r49-db.") as temp:
    root = Path(temp)
    fts_case(root)
    sql_case()
    backup_cases(root)
    for gc in (0, 1):
        file = root / f"custom-vfs-{gc}.db"
        run("--vfs", file, stress=gc)
        with sqlite3.connect(file) as oracle:
            assert oracle.execute("PRAGMA integrity_check").fetchone() == ("ok",)
            assert oracle.execute("SELECT * FROM items").fetchall() == [(1, "committed")]
        print(f"Registered C VFS handles DELETE pager writes and journal I/O, GC stress={gc}: PASS")
    for gc in (0, 1):
        run("--extensions", stress=gc)
        print(f"C parameter expansion, UTF-16, statement lifecycle and string builder, GC stress={gc}: PASS")
