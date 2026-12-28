# TJ shared WAL

Create a database and its index with `wal::createShared(path)`, or initialize
an existing supported database with `wal::initializeShared(path)`. Initialization
requires exclusive access. Both functions live in `lib/sqlite_wal`.

```tj
import "lib/sqlite"
import "lib/sqlite_wal"

fn main():
    wal::createShared("game.db")
    let tx=wal::beginShared("game.db")
    let none=[]sqlite::Value{}
    wal::execute(tx.tx,"CREATE TABLE players (id INTEGER PRIMARY KEY, name TEXT)",none)
    wal::execute(tx.tx,"INSERT INTO players VALUES (1, 'Beetle')",none)
    wal::commitShared(tx)
    wal::truncateShared("game.db")
```

Use `wal::sharedSnapshot` for a materialized read snapshot. A shared commit
can report a busy lock or a snapshot conflict. Roll back and start a new
transaction after a conflict. After an interrupted commit, inspect the
database before retrying because the commit may have reached the WAL.

`wal::checkpointShared` backfills without shrinking the WAL.
`wal::truncateShared` also resets and truncates it. Both return busy when
readers or writers prevent the operation. Never remove live sidecar files.
`wal::checkpointOffline` requires exclusive access.

The implementation uses TJ for database and WAL logic and runtime primitives
for OS locks, mapped index publication, checksums and sync. It does not link
to SQLite. The Python qualification uses SQLite as an independent test oracle.
Local filesystems with SQLite-compatible Unix locking are required. On macOS,
POSIX locks are process scoped. Do not mix these operations with another
SQLite library, the exclusive pager, or raw handles to the same database in
the same process.

Run `sh tests/db/run-r39-qualification.sh` after bootstrap.
