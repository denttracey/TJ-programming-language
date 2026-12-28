#!/usr/bin/env python3
"""Compare TJ numeric expressions, trigger execution and window rows with SQLite."""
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
        elif isinstance(value, bytes):
            fields.append("blob:" + value.hex())
        else:
            fields.append("text:" + value.encode().hex())
    return "|".join(fields)


def run(mode, path, *commands):
    result = subprocess.run([exe, mode, str(path), *commands], capture_output=True,
                            text=True, timeout=120)
    assert result.returncode == 0, (commands, result.stdout, result.stderr)
    return result.stdout.splitlines()


def differential(path, statements, queries, rejects=()):
    with closing(sqlite3.connect(":memory:", isolation_level=None)) as upstream:
        for sql in statements:
            upstream.execute(sql)
        for sql in rejects:
            try:
                upstream.execute(sql)
            except sqlite3.DatabaseError:
                continue
            raise AssertionError(f"SQLite accepted invalid statement {sql}")
        expected = [wire(row) for sql in queries for row in upstream.execute(sql)]
    actual = run("create", path, *statements, *["@reject " + sql for sql in rejects],
                 *["@query " + sql for sql in queries])
    assert actual == ["rejected"] * len(rejects) + expected, (actual, expected)
    with closing(sqlite3.connect(path)) as c:
        assert c.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
        assert [wire(row) for sql in queries for row in c.execute(sql)] == expected
    return expected


with tempfile.TemporaryDirectory() as directory:
    root = Path(directory)
    path = root / "expressions.db"
    statements = [
        "CREATE TABLE items (id INTEGER PRIMARY KEY, lo INTEGER, hi INTEGER, "
        "tag TEXT, CHECK (lo <= hi AND hi - lo <= 20))",
        "INSERT INTO items VALUES (1,1+2,4*3,lower('ABC')), (2,2,10,'xyz'), (3,NULL,7,NULL)",
        "UPDATE items SET lo = lo+1, hi = lo+12, tag = tag || '!' WHERE id=2",
    ]
    queries = [
        "SELECT id,lo,hi,tag FROM items WHERE hi > lo * 2 AND (lo + hi) BETWEEN 4 AND 30 ORDER BY id",
        "SELECT id, CASE WHEN lo IS NULL THEN 'missing' WHEN hi>10 THEN 'high' ELSE 'low' END AS grade "
        "FROM items ORDER BY id",
        "SELECT CASE 2 WHEN 1 THEN 'one' WHEN 2 THEN 'two' END, typeof(8/3), 8/3, 8/3.0, -8%3, 9/0",
        "SELECT typeof(9223372036854775807+1), 9223372036854775807+1, "
        "typeof(-9223372036854775808), 1 OR NULL, NULL AND 0, NULL IS NOT NULL",
        "SELECT coalesce(NULL, 'keep', abs(-9223372036854775808)), ifnull(NULL,7), nullif(1,1.0), "
        "length('aé雪'), length(X'00ff80'), hex(X'00ff80'), upper('éz'), lower('ÄBC')",
        "SELECT 1+2*3, (1+2)*3, -(-5), +'7', '2x'+4, 5 IS TRUE, 0 IS FALSE, NULL IS FALSE",
        "SELECT id FROM items WHERE id IN (hi, lo, 1+1) OR NOT (lo > hi) ORDER BY id",
        "SELECT 'ApPle' LIKE 'a%le', 'a雪c' LIKE 'a_c', 'é' LIKE 'É', "
        "'a_b' LIKE 'a!_b' ESCAPE '!', 'abc' NOT LIKE 'a%', 'test' LIKE 't%' ESCAPE NULL",
        "SELECT -+(0.0), abs('-9223372036854775808')",
    ]
    differential(path, statements, queries, ["UPDATE items SET hi=lo-1 WHERE id=1"])
    print("Typed SQL expressions, numeric overflow, NULL and expression constraints: PASS")

    path = root / "triggers.db"
    statements = [
        "CREATE TABLE entries (id INTEGER PRIMARY KEY, qty INT)",
        "CREATE TABLE audit (id INTEGER PRIMARY KEY, event TEXT, item INT, before_qty INT, after_qty INT)",
        "CREATE TABLE totals (id INTEGER PRIMARY KEY, qty INT)",
        "INSERT INTO totals VALUES (1,0)",
        "CREATE TRIGGER entries AFTER INSERT ON entries WHEN NEW.qty > 0 BEGIN "
        "INSERT INTO audit(event,item,after_qty) VALUES ('new.id', NEW.id, NEW.qty); "
        "UPDATE totals SET qty=qty+NEW.qty WHERE id=1; END",
        "CREATE TRIGGER changed AFTER UPDATE OF qty ON entries FOR EACH ROW "
        "WHEN NEW.qty != OLD.qty BEGIN INSERT INTO audit(event,item,before_qty,after_qty) "
        "VALUES ('change', NEW.id, OLD.qty, NEW.qty); "
        "UPDATE totals SET qty=qty+NEW.qty-OLD.qty WHERE id=1; END",
        "CREATE TRIGGER reject_qty BEFORE INSERT ON entries WHEN NEW.qty < 0 "
        "BEGIN SELECT RAISE(ABORT, 'negative quantity'); END",
        "CREATE TRIGGER removed AFTER DELETE ON entries BEGIN "
        "INSERT INTO audit(event,item,before_qty) VALUES ('remove',OLD.id,OLD.qty); "
        "UPDATE totals SET qty=qty-OLD.qty WHERE id=1; END",
        "CREATE VIEW intake AS SELECT id,qty FROM entries",
        "CREATE TRIGGER incoming INSTEAD OF INSERT ON intake BEGIN "
        "INSERT INTO entries VALUES (NEW.id, NEW.qty); END",
        "CREATE TRIGGER revise INSTEAD OF UPDATE ON intake BEGIN "
        "UPDATE entries SET qty=NEW.qty WHERE id=OLD.id; END",
        "INSERT INTO entries VALUES (11,3),(12,7)",
        "UPDATE entries SET qty=qty+1 WHERE qty>0",
        "INSERT INTO intake VALUES (13,4)",
        "UPDATE intake SET qty=6 WHERE id=13",
        "DELETE FROM entries WHERE id=12",
    ]
    queries = ["SELECT * FROM entries ORDER BY id", "SELECT * FROM totals", "SELECT * FROM audit ORDER BY id"]
    expected = differential(path, statements, queries, ["INSERT INTO entries VALUES (20,4),(21,-1)"])
    assert run("open", path, *["@query " + sql for sql in queries]) == expected
    run("open", path, "INSERT INTO entries VALUES (14,5)")
    with closing(sqlite3.connect(path)) as c:
        assert c.execute("SELECT qty FROM totals").fetchone() == (15,)
        assert c.execute("SELECT count(*) FROM sqlite_schema WHERE type='trigger' AND rootpage=0").fetchone() == (6,)
        c.execute("INSERT INTO intake VALUES (15,2)")
        assert c.execute("SELECT qty FROM totals").fetchone() == (17,)
        assert c.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
    print("Persisted row triggers, view triggers, nested execution and statement rollback: PASS")

    upstream_path = root / "upstream.db"
    with closing(sqlite3.connect(upstream_path, isolation_level=None)) as c:
        c.execute("PRAGMA journal_mode=WAL")
        c.execute("PRAGMA wal_autocheckpoint=0")
        c.execute("CREATE TABLE source (id INTEGER PRIMARY KEY, value INT)")
        c.execute("CREATE TABLE log (id INT, value INT)")
        c.execute("CREATE TRIGGER saved AFTER INSERT ON source BEGIN "
                  "INSERT INTO log VALUES (NEW.id, NEW.value); END")
        assert run("open", upstream_path, "INSERT INTO source VALUES (1,5)", "@query SELECT * FROM log") == [wire((1, 5))]
        assert list(c.execute("SELECT * FROM log")) == [(1, 5)]
        run("open", upstream_path, "DROP TABLE source")
        assert c.execute("SELECT count(*) FROM sqlite_schema WHERE type='trigger'").fetchone() == (0,)
        assert c.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
    print("Upstream trigger import and implicit catalog cleanup: PASS")

    windows = root / "windows.db"
    commands = [
        "CREATE TABLE measurements (id INTEGER PRIMARY KEY, lane TEXT, score INT)",
        "INSERT INTO measurements VALUES (1,'a',9),(2,'a',9),(3,'a',2),(4,'a',NULL),(5,'b',5),(6,'b',2)",
    ]
    queries = [
        "SELECT id, row_number() OVER (PARTITION BY lane ORDER BY score DESC,id) AS rn, "
        "rank() OVER (PARTITION BY lane ORDER BY score DESC) AS r, "
        "dense_rank() OVER (PARTITION BY lane ORDER BY score DESC) AS dr, "
        "percent_rank() OVER (PARTITION BY lane ORDER BY score DESC) AS pr, "
        "cume_dist() OVER (PARTITION BY lane ORDER BY score DESC) AS cd "
        "FROM measurements ORDER BY id",
        "SELECT id, ntile(3) OVER (PARTITION BY lane ORDER BY id) AS bucket, "
        "lag(score,1,-99) OVER (PARTITION BY lane ORDER BY id) AS previous, "
        "lead(score,1,-99) OVER (PARTITION BY lane ORDER BY id) AS following "
        "FROM measurements ORDER BY id",
        "SELECT id, first_value(score) OVER (PARTITION BY lane ORDER BY score DESC) AS best, "
        "last_value(score) OVER (PARTITION BY lane ORDER BY id ROWS BETWEEN CURRENT ROW AND 1 FOLLOWING) AS future, "
        "nth_value(score,2) OVER (PARTITION BY lane ORDER BY id ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING) AS second "
        "FROM measurements ORDER BY id",
        "SELECT id, count(*) OVER (PARTITION BY lane) AS total, "
        "count(score) OVER (PARTITION BY lane ORDER BY score DESC) AS seen, "
        "sum(score) OVER (PARTITION BY lane ORDER BY id ROWS BETWEEN 1 PRECEDING AND CURRENT ROW) AS rolling, "
        "avg(score) OVER (PARTITION BY lane ORDER BY id ROWS BETWEEN 1 PRECEDING AND CURRENT ROW) AS mean, "
        "min(score) OVER (PARTITION BY lane ORDER BY id ROWS BETWEEN CURRENT ROW AND 1 FOLLOWING) AS least, "
        "max(score) OVER (ORDER BY id ROWS BETWEEN 50 FOLLOWING AND 51 FOLLOWING) AS empty "
        "FROM measurements ORDER BY id",
        "SELECT id, row_number() OVER (ORDER BY score DESC,id) AS rn "
        "FROM measurements WHERE score IS NOT NULL ORDER BY rn DESC LIMIT 2",
        "WITH RECURSIVE n(x) AS (SELECT 1 UNION ALL SELECT x+1 FROM n WHERE x<5) SELECT x FROM n ORDER BY x",
        "SELECT a.id AS left_id, b.id AS right_id FROM measurements AS a LEFT JOIN measurements AS b "
        "ON a.lane=b.lane AND a.id < b.id AND b.score IS NOT NULL "
        "WHERE a.id <= 2 ORDER BY left_id,right_id",
    ]
    differential(windows, commands, queries)
    print("Window peers, offsets, ranking, aggregate frames and recursive arithmetic: PASS")
