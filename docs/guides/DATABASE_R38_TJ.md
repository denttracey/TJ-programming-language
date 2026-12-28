# Shared SQLite WAL in TJ

Import `lib/sqlite` and `lib/sqlite_wal`. For a database with an initialized
SQLite WAL index, use the detached transaction API.

```tj
import "lib/sqlite"
import "lib/sqlite_wal"

fn main():
    let tx=wal::beginShared("game.db")
    wal::execute(tx.tx,"INSERT INTO players (id, name) VALUES (?, ?)",
        [sqlite::integerValue(42),sqlite::textValue("Beetle")])
    wal::commitShared(tx)
```

`wal::sharedSnapshot(path)` returns a materialized, stable tree state.
`wal::querySnapshot` queries that state. `wal::commitShared` reports a
conflict when the starting state changed and reports busy when another
writer holds the lock. Roll back the detached transaction after a conflict
and start a fresh one. A failure after writing a commit frame can be
indeterminate. Check the database before retrying.

`wal::checkpointShared(path)` backfills when no readers or writers are
active. It leaves the WAL allocated. `wal::checkpointOffline(path)` requires
exclusive access and truncates the WAL after recovery. The existing
`wal::open` and `wal::create` APIs remain available for exclusive operation.
Initialize the shared index with a SQLite connection before using shared
writes. If the index has been reset to zero frames, a SQLite commit must
initialize the WAL again.

Shared operations serialize within a TJ process and use nonblocking file
locks across processes. On macOS, POSIX record locks are process scoped.
Do not mix these APIs with another SQLite library or raw handles for the
same database in the same process. The existing exclusive pager must also
remain closed during shared operations. Use a local filesystem supporting
SQLite's Unix locking protocol.

Run `sh tests/db/run-r38-qualification.sh` after bootstrap. The Python
qualification uses the standard-library SQLite binding as an independent
test oracle. TJ's implementation does not link to SQLite.
