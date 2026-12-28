#!/usr/bin/env python3
"""Differential tests for relation expansion and SQLite foreign keys."""
from contextlib import closing
from pathlib import Path
import sqlite3
import struct
import subprocess
import sys
import tempfile

exe = sys.argv[1]


def wire(row):
    fields = ["row"]
    for value in row:
        if value is None:
            fields.append("null:")
        elif isinstance(value, int):
            fields.append(f"integer:{value}")
        elif isinstance(value, float):
            fields.append("real:" + struct.pack(">d", value).hex())
        else:
            fields.append("text:" + value.encode().hex())
    return "|".join(fields)


def run(mode, path, *commands, rejected=False):
    result = subprocess.run([exe, mode, str(path), *commands], capture_output=True,
                            text=True, timeout=120)
    if rejected:
        assert result.returncode != 0, (commands, result.stdout)
        return result.stderr
    assert result.returncode == 0, (commands, result.stdout, result.stderr)
    return result.stdout.splitlines()


def rejects(conn, sql):
    try:
        conn.execute(sql)
    except sqlite3.DatabaseError:
        return
    raise AssertionError(("upstream SQLite accepted invalid SQL", sql))


with tempfile.TemporaryDirectory() as directory:
    root = Path(directory)
    disk = root / "tj.db"
    schema = [
        "CREATE TABLE parent (id INTEGER PRIMARY KEY, a TEXT, b INTEGER)",
        "CREATE UNIQUE INDEX parent_key ON parent (a, b)",
        "CREATE TABLE child (id INTEGER PRIMARY KEY, a TEXT, b INTEGER, "
        "CONSTRAINT parent_fk FOREIGN KEY (a,b) REFERENCES parent(a,b))",
        "CREATE TABLE deferred (id INTEGER PRIMARY KEY, pid INT "
        "REFERENCES parent DEFERRABLE INITIALLY DEFERRED)",
        "INSERT INTO parent VALUES (1,'abc',5),(2,'xyz',8)",
        "INSERT INTO child VALUES (1,'abc',5),(2,NULL,7)",
        "CREATE VIEW named_child AS SELECT id, a AS label, b FROM child WHERE b >= 5",
        "CREATE VIEW outer_view (code, code_qty) AS SELECT label,b FROM named_child",
        "CREATE VIEW temp_check AS SELECT * FROM outer_view",
        "DROP VIEW temp_check",
    ]
    errors = [
        "INSERT INTO child VALUES (3,'abc',5),(4,'absent',5)",
        "UPDATE parent SET b=6 WHERE id=1",
        "DELETE FROM parent WHERE id=1",
        "DROP TABLE parent",
        "DROP VIEW parent",
        "DROP TABLE named_child",
    ]
    repair = [
        "INSERT INTO parent VALUES (9,'new',2)",
        "CREATE TABLE built (label TEXT, qty INTEGER)",
        "INSERT INTO built WITH subset(label, qty) AS (SELECT code, code_qty FROM outer_view) "
        "SELECT label,qty FROM subset",
    ]
    queries = [
        "SELECT * FROM named_child ORDER BY id",
        "SELECT * FROM outer_view ORDER BY code_qty",
        "SELECT * FROM built ORDER BY qty",
        "WITH first_cte AS (SELECT a AS name, b AS qty FROM parent WHERE b >= 5), "
        "second_cte (who, amount) AS MATERIALIZED (SELECT name,qty FROM first_cte WHERE qty < 8) "
        "SELECT who,amount FROM second_cte ORDER BY amount",
        "WITH parent (extra) AS (SELECT 99) SELECT * FROM parent",
        "WITH empty_view AS (SELECT code FROM outer_view WHERE code_qty > 90) SELECT COUNT(*) FROM empty_view",
        "SELECT id, pid FROM deferred",
    ]
    with closing(sqlite3.connect(":memory:", isolation_level=None)) as oracle:
        oracle.execute("PRAGMA foreign_keys=ON")
        oracle.execute("BEGIN")
        for sql in schema:
            oracle.execute(sql)
        for sql in errors:
            rejects(oracle, sql)
        oracle.execute("INSERT INTO deferred VALUES (1,9)")
        rejects(oracle, "COMMIT")
        for sql in repair:
            oracle.execute(sql)
        oracle.execute("COMMIT")
        expected = [wire(row) for sql in queries for row in oracle.execute(sql)]

    out = run("create", disk, *schema, *["@reject " + sql for sql in errors],
              "INSERT INTO deferred VALUES (1,9)", "@commit-reject", *repair,
              *["@query " + sql for sql in queries])
    assert out == ["rejected"] * len(errors) + ["rejected commit"] + expected, out
    assert run("open", disk, *["@query " + sql for sql in queries]) == expected
    with closing(sqlite3.connect(disk)) as c:
        assert c.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
        assert not c.execute("PRAGMA foreign_key_check").fetchall()
        assert [wire(row) for sql in queries for row in c.execute(sql)] == expected
        # Cross-check that views are real SQLite catalog objects with root 0.
        assert c.execute("select name,rootpage from sqlite_schema where type='view' order by name").fetchall() == [
            ("named_child", 0), ("outer_view", 0)
        ]
    print("Immediate and deferred foreign keys, persisted views, ordinary CTEs: PASS")

    upstream = root / "upstream.db"
    cte = ("WITH first(k) AS (SELECT id FROM upstream_view WHERE id>=?), "
           "second (k) AS (SELECT k FROM first WHERE k<?) SELECT * FROM second ORDER BY k")
    with closing(sqlite3.connect(upstream, isolation_level=None)) as c:
        c.execute("CREATE TABLE base (id INT, name TEXT)")
        c.executemany("INSERT INTO base VALUES (?,?)", [(1, "a"), (2, "b"), (3, "c")])
        c.execute("CREATE VIEW upstream_view AS SELECT id, name FROM base")
        assert run("file", upstream, "SELECT * FROM upstream_view ORDER BY id") == [
            wire((1, "a")), wire((2, "b")), wire((3, "c"))
        ]
        # Restrict this check to a plain input so physical file and CTE
        # binding behavior can also be checked independently.
        unbound = cte.replace(">=?", ">=1").replace("<?", "<3")
        assert run("file", upstream, unbound) == [wire(row) for row in c.execute(cte, (1, 3))]
        c.execute("PRAGMA journal_mode=WAL")
        c.execute("PRAGMA wal_autocheckpoint=0")
        c.execute("INSERT INTO base VALUES (4,'d')")
        assert run("open", upstream, "@query-bind " + cte) == [wire((1,)), wire((2,))]
        assert c.execute("PRAGMA integrity_check").fetchall() == [("ok",)]

    err = run("open", disk, "@query WITH c AS (SELECT * FROM c) SELECT * FROM c", rejected=True)
    assert "recursive or forward" in err
    print("Upstream SQLite view import, query scope and recursive rejection: PASS")


    actions = root / "actions.db"
    statements = [
        "CREATE TABLE base (id INTEGER PRIMARY KEY, k TEXT)",
        "CREATE UNIQUE INDEX bases ON base(k)",
        "CREATE TABLE child (id INTEGER PRIMARY KEY, k TEXT REFERENCES base(k) "
        "ON UPDATE CASCADE ON DELETE CASCADE)",
        "CREATE TABLE grandson (id INTEGER PRIMARY KEY, child INT REFERENCES child "
        "ON DELETE CASCADE)",
        "CREATE TABLE nullable (id INTEGER PRIMARY KEY, k TEXT REFERENCES base(k) "
        "ON DELETE SET NULL)",
        "CREATE TABLE defaults (id INTEGER PRIMARY KEY, k TEXT DEFAULT 'backup' "
        "REFERENCES base(k) ON DELETE SET DEFAULT)",
        "CREATE TABLE protected (id INTEGER PRIMARY KEY, k TEXT REFERENCES base(k) "
        "ON DELETE RESTRICT DEFERRABLE INITIALLY DEFERRED)",
        "INSERT INTO base VALUES (1,'active'),(2,'backup'),(3,'keep'),(4,'locked')",
        "INSERT INTO child VALUES (10,'active'),(11,'keep')",
        "INSERT INTO grandson VALUES (20,10),(21,11)",
        "INSERT INTO nullable VALUES (30,'active')",
        "INSERT INTO defaults VALUES (40,'active')",
        "INSERT INTO protected VALUES (50,'locked')",
        "UPDATE base SET k='renamed' WHERE id=3",
        "DELETE FROM base WHERE id=1",
    ]
    rejected = ["DELETE FROM base WHERE id=2", "DELETE FROM base WHERE id=4"]
    queries = ["SELECT * FROM " + name + " ORDER BY id" for name in
               ("base", "child", "grandson", "nullable", "defaults", "protected")]
    with closing(sqlite3.connect(":memory:", isolation_level=None)) as oracle:
        oracle.execute("PRAGMA foreign_keys=ON")
        oracle.execute("BEGIN")
        for statement in statements:
            oracle.execute(statement)
        for statement in rejected:
            rejects(oracle, statement)
        oracle.execute("COMMIT")
        expected = [wire(row) for query in queries for row in oracle.execute(query)]
    actual = run("create", actions, *statements, *["@reject " + s for s in rejected],
                 *["@query " + q for q in queries])
    assert actual == ["rejected"] * len(rejected) + expected, (actual, expected)
    with closing(sqlite3.connect(actions)) as c:
        assert c.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
        assert not c.execute("PRAGMA foreign_key_check").fetchall()
    print("Cross-table CASCADE, SET NULL, SET DEFAULT and RESTRICT: PASS")


    graph = root / "graph.db"
    commands = [
        "CREATE TABLE edges (src INT, dst INT)",
        "INSERT INTO edges VALUES (1,2),(1,3),(2,4),(3,4),(4,1),(7,8),(7,8)",
    ]
    recursive = [
        "WITH RECURSIVE reach(id) AS (SELECT 1 UNION "
        "SELECT e.dst FROM edges AS e JOIN reach AS r ON e.src=r.id) SELECT id FROM reach ORDER BY id",
        "WITH RECURSIVE reach(id) AS (SELECT 7 UNION ALL "
        "SELECT e.dst FROM edges AS e JOIN reach AS r ON e.src=r.id) SELECT id FROM reach ORDER BY id",
    ]
    with closing(sqlite3.connect(":memory:")) as oracle:
        for command in commands:
            oracle.execute(command)
        expected = [wire(row) for query in recursive for row in oracle.execute(query)]
    assert run("create", graph, *commands, *["@query " + q for q in recursive]) == expected
    print("Recursive CTE deduplication, cycle handling and UNION ALL multiplicity: PASS")
