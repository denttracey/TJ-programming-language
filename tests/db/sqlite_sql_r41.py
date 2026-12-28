#!/usr/bin/env python3
"""Cross-check TJ SQL with SQLite and inspect databases written by TJ."""
from contextlib import closing
from pathlib import Path
import sqlite3
import struct
import subprocess
import sys
import tempfile

exe = sys.argv[1]


def run(mode, path, *sql):
    proc = subprocess.run([exe, mode, str(path), *sql], capture_output=True,
                          text=True, timeout=120)
    if proc.returncode:
        raise AssertionError((mode, proc.stderr, proc.stdout))
    return proc.stdout.splitlines()


def wire(row):
    fields = ["row"]
    for value in row:
        if value is None:
            fields.append("null:")
        elif isinstance(value, int):
            fields.append(f"integer:{value}")
        elif isinstance(value, float):
            fields.append("real:" + struct.pack(">d", value).hex())
        elif isinstance(value, str):
            fields.append("text:" + value.encode().hex())
        else:
            fields.append("blob:" + value.hex())
    return "|".join(fields)


with tempfile.TemporaryDirectory() as directory:
    root = Path(directory)
    db = root / "tj.db"
    schema = (
        "CREATE TABLE inventory (id INTEGER PRIMARY KEY, "
        "label VARCHAR(80) NOT NULL DEFAULT 'new', qty INT DEFAULT 1 "
        "CHECK (qty BETWEEN 0 AND 100), version NUMERIC DEFAULT 2, "
        "price DOUBLE PRECISION DEFAULT .5, data BLOB DEFAULT X'00ff', "
        "CONSTRAINT quantity_check CHECK (qty IS NULL OR qty IN (0, 1, 5, 25)))"
    )
    statements = [
        schema,
        "/* multiple rows */ INSERT INTO inventory(id,label,qty,version,price) "
        "VALUES (8,'beta',5,3.0e+0,1.25), (1,'alpha',NULL,'001',-2.5), "
        "(4,'alpha',TRUE,2,2), (6,'gamma',0,2.5,1e2)",
        "-- defaults apply to omitted columns\nINSERT INTO inventory DEFAULT VALUES",
        "INSERT INTO inventory(id,label) VALUES (?, ?)",
        "CREATE TABLE copied (label TEXT NOT NULL, qty INT)",
        "INSERT INTO copied SELECT label, qty FROM inventory WHERE id BETWEEN 4 AND 8",
        "CREATE UNIQUE INDEX label_qty ON inventory (label, qty ASC)",
        "SAVEPOINT outer_edit",
        "UPDATE inventory SET qty = 25 WHERE id = 8",
        "SAVEPOINT inner_edit",
        "DROP INDEX label_qty",
        "DELETE FROM inventory WHERE id = 1",
        "ROLLBACK TRANSACTION TO SAVEPOINT outer_edit",
        "RELEASE SAVEPOINT outer_edit",
        "CREATE UNIQUE INDEX IF NOT EXISTS label_qty ON inventory (label, qty)",
        "DROP INDEX IF EXISTS absent",
        "DROP TABLE IF EXISTS absent",
    ]
    failures = [
        "INSERT INTO inventory (id, label, qty) VALUES (50,'transient',5), (51,'bad',3)",
        "INSERT INTO inventory (id, label) VALUES (50,NULL)",
        "INSERT INTO inventory (id, label, qty) VALUES (50,'unique',0), (51,'beta',5)",
        "UPDATE inventory SET qty = -1 WHERE id = 8",
        "ALTER TABLE inventory ADD COLUMN impossible INT NOT NULL",
    ]
    queries = [
        "SELECT * FROM inventory ORDER BY id",
        "SELECT * FROM copied ORDER BY rowid",
        "SELECT id FROM inventory WHERE qty NOT IN (0, 25, NULL) ORDER BY id",
        "SELECT id FROM inventory WHERE version BETWEEN 2.0 AND 3 ORDER BY id",
        "SELECT DISTINCT label FROM inventory ORDER BY label LIMIT 2 OFFSET 1",
        "SELECT COUNT(DISTINCT label) AS labels FROM inventory",
        "SELECT qty, COUNT(*) AS total FROM inventory GROUP BY qty HAVING total >= 1 ORDER BY qty",
        "SELECT label FROM copied UNION SELECT label FROM inventory ORDER BY 1",
        "SELECT qty FROM copied UNION ALL SELECT 25 ORDER BY 1 DESC LIMIT 3 OFFSET 1",
        "SELECT qty FROM copied INTERSECT SELECT qty FROM inventory WHERE id IN (4,8) ORDER BY 1",
        "SELECT 0 EXCEPT SELECT qty FROM copied ORDER BY 1",
        "SELECT 42 AS answer, X'00ff' AS payload, 3.5 AS decimal",
    ]
    with closing(sqlite3.connect(":memory:")) as oracle:
        for statement in statements:
            oracle.execute(statement, (25, "bound") if "VALUES (?, ?)" in statement else ())
        for statement in failures:
            try:
                oracle.execute(statement)
            except sqlite3.DatabaseError:
                pass
            else:
                raise AssertionError((statement, "unexpected upstream success"))
        expected = [wire(row) for query in queries for row in oracle.execute(query)]
        commands = ["@bind " + sql if "VALUES (?, ?)" in sql else sql for sql in statements]
        commands += ["@reject " + sql for sql in failures]
        commands += ["@query " + sql for sql in queries]
        actual = run("create", db, *commands)
        assert actual == ["rejected"] * len(failures) + expected, (actual, expected)
        with closing(sqlite3.connect(db)) as check:
            assert check.execute("pragma integrity_check").fetchall() == [("ok",)]
            assert check.execute("select count(*) from inventory indexed by label_qty").fetchone() == (6,)
            for query in queries:
                assert list(check.execute(query)) == list(oracle.execute(query)), query
    print("Multi-row SQL, constraints, types, predicates, compound queries and savepoints: PASS")

    # Import a short SQLite record that predates ALTER ADD COLUMN. Test the
    # immutable reader, shared transaction updates and upstream integrity.
    existing = root / "existing.db"
    with closing(sqlite3.connect(existing, isolation_level=None)) as c:
        c.execute("create table events(id integer primary key, name text)")
        c.execute("insert into events values (1,'old')")
        c.execute("alter table events add column level INT not null default 2")
        assert run("file", existing, "select * from events") == [wire((1, "old", 2))]
        c.execute("pragma journal_mode=wal")
        c.execute("pragma wal_autocheckpoint=0")
        c.execute("insert into events values (2,'new',4)")
        actual = run("open", existing,
                     "ALTER TABLE events ADD COLUMN tag TEXT DEFAULT 'ready' CHECK (tag != 'bad')",
                     "UPDATE events SET level = 5 WHERE id = 1",
                     "@query SELECT * FROM events ORDER BY id")
        assert actual == [wire((1, "old", 5, "ready")), wire((2, "new", 4, "ready"))]
        assert c.execute("pragma integrity_check").fetchall() == [("ok",)]
        assert list(c.execute("select * from events order by id")) == [
            (1, "old", 5, "ready"), (2, "new", 4, "ready")
        ]
    print("Upstream short records and durable ALTER ADD COLUMN: PASS")

    # Numeric index order must distinguish the large integer from the
    # nearest exactly representable double and merge equal numeric keys.
    numeric = root / "numeric.db"
    run("create", numeric,
        "CREATE TABLE numbers (id INTEGER PRIMARY KEY, v BLOB)",
        "INSERT INTO numbers VALUES (1,9007199254740993),(2,9007199254740992.0),"
        "(3,9007199254740992), (4,-0.0), (5,0), (6,NULL)",
        "CREATE INDEX value_order ON numbers (v)",
        "@query SELECT DISTINCT v FROM numbers ORDER BY v")
    with closing(sqlite3.connect(numeric)) as c:
        assert c.execute("pragma integrity_check").fetchall() == [("ok",)]
        assert [row[0] for row in c.execute("select id from numbers indexed by value_order order by v,id")] == [
            6, 4, 5, 2, 3, 1
        ]
    print("Mixed numeric index ordering: PASS")
