# TJ SQLite SQL

This example creates a shared WAL database, checks a constraint, and commits an insert.

```tj
import "lib/sqlite"
import "lib/sqlite_wal"

fn main():
    let path="inventory.db"
    wal::createShared(path)
    let tx=wal::beginShared(path)
    let params=[]sqlite::Value{}
    wal::execute(tx.tx,"CREATE TABLE items (id INTEGER PRIMARY KEY, qty INTEGER DEFAULT 1 CHECK (qty >= 0))",params)
    wal::execute(tx.tx,"INSERT INTO items (id) VALUES (1), (2)",params)
    wal::execute(tx.tx,"SAVEPOINT adjustment",params)
    wal::execute(tx.tx,"UPDATE items SET qty = 4 WHERE id = 2",params)
    wal::execute(tx.tx,"RELEASE adjustment",params)
    wal::commitShared(tx)
```

`wal::execute` accepts SQL index statements and savepoints on a transaction created with the existing WAL API. `ROLLBACK TO` restores tables and indexes and keeps the named savepoint active. Commit the outer transaction through the WAL API. Keep the existing busy, conflict and crash-outcome handling.

Compound queries require explicit result columns. Their final ORDER BY uses column ordinals. HAVING can compare a projected column or aggregate alias to a supported literal. SUM and AVG still require integer inputs. Arithmetic expressions, general CHECK expressions and real-to-text affinity conversion require further work. Index SQL accepts ordinary ascending columns with the default BINARY collation.

After bootstrapping, run the differential test and the WAL regressions.

```sh
sh tests/db/run-r41-qualification.sh
sh tests/db/run-r40-qualification.sh
sh tests/db/run-pager-qualification.sh
```

Python's standard-library SQLite checks SQL results, index ordering and file integrity in the qualification suite.
