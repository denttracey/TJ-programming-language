# R36 database guide

The SQLite and Redis algorithms remain in TJ. Native runtime primitives
provide file I/O, locks, synchronization and sockets. Python SQLite is used
only by the test oracle.

## Qualification

From the source root, with Go, Clang and Python 3 available, run

```sh
TJ_COMPILER_R25_GRAPH=1 bash scripts/bootstrap/bootstrap.sh -O0
sh tests/db/run-r36-qualification.sh
sh tests/db/run-pager-qualification.sh
sh tests/db/run-qualification.sh
```

The R36 script compiles and runs tests with both Stage 0 and rebuilt Stage 2.
It also runs the small benchmark in `examples/database_benchmark.tj`.
Measurements depend on the machine and are not performance guarantees.

## SQLite writes

`wal::begin`, `wal::execute`, `wal::commitTransaction` and
`wal::rollback` retain the R35 interface. Same-size replacements in a
non-indexed column can patch an existing leaf page when the record has no
overflow chain and its old encoding matches the page. Inserts, deletes,
indexed updates, size changes and schema changes currently bulk-build the
image. The fallback compares pages before writing the WAL, but can still
allocate the entire image in memory. All transactions currently materialize
table rows in memory.

## Detached snapshots

```tj
import "lib/sqlite"
import "lib/sqlite_wal"

fn main():
    let snapshot=wal::snapshot(arg(0))
    let rows=wal::querySnapshot(snapshot,"SELECT COUNT(*) FROM items",[]sqlite::Value{})
    println(rows[0].values[0].integer)
    let tx=wal::beginDetached(arg(0))
    try:
        wal::execute(tx.tx,"UPDATE items SET name = ? WHERE id = ?",[sqlite::textValue("pear"),sqlite::integerValue(1)])
        wal::commitDetached(tx)
    catch err:
        wal::rollback(tx.tx)
        throw err
```

Use an existing supported database. Detached snapshots release the file lock
after loading. A commit reacquires an exclusive lock, compares the complete
starting logical state and commits or reports a conflict. Retry a conflict by
starting a new transaction. Lock acquisition waits up to five seconds for
these APIs. `wal::openWait` accepts an explicit timeout.

This is optimistic concurrency for TJ clients with materialized snapshots.
SQLite shared-memory WAL coordination and simultaneous live page readers
are still unimplemented. An active external SQLite connection can prevent
TJ from acquiring the exclusive lock. Avoid opening the same database
through another API in the same process while a store is open. POSIX
process-scoped locks can be released by closing another descriptor.

## SQL and Redis

SQL supports single-table SELECT with column projections or COUNT(*),
comparisons, Boolean predicates, null tests, ordering and limit/offset.
UPDATE and DELETE accept the same predicates. Joins, subqueries, general
expressions, full affinity conversion and complete SQLite SQL remain pending.

Redis supports RESP2 and HELLO 3 with selected RESP3 types. New commands
include WATCH, UNWATCH, HMGET, HSETNX, HINCRBY, LPUSHX, RPUSHX, SUNION,
SINTER, SDIFF, RENAME, RENAMENX, UNLINK, KEYS and SCAN. SCAN uses a sorted
key snapshot per call and an offset cursor. Mutations during a scan can
change its results. WATCH tracks key versions in memory. Full Redis command,
RESP3, persistence, replication, cluster and security compatibility remains
unfinished. The example server listens on loopback.

## Safety

The R35 limits still apply, including 4096-byte WAL-mode UTF-8 databases,
ordinary rowid tables and supported BINARY indexes. Use disposable copies.
WAL files must stay with their database during recovery. This preview has
Linux test evidence. macOS and Windows qualification remains outstanding.
