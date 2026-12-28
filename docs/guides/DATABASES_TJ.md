# TJ SQLite and Redis preview

The database code lives in `lib/sqlite.tj` and `lib/redis.tj`. Both engines
are written in TJ and use the existing TJ runtime. No SQLite or Redis library
or server is linked. PostgreSQL is outside this project.

**Full compatibility remains the goal. This preview is incomplete.** Do not
use it as a drop-in replacement for SQLite or Redis in production.

## SQLite

The reader inspects checkpointed UTF-8 SQLite 3 files with ordinary rowid
tables. It follows interior and overflow pages, preserves blobs and raw
IEEE-754 real values, and rejects WAL/journal sidecars. Use an immutable copy
with no concurrent writers. There is no SQLite locking or recovery.

The in-memory SQL workspace supports a restricted grammar

- CREATE TABLE and DROP TABLE with simple column declarations
- INSERT with one VALUES row, optional column names and bound parameters
- UPDATE with literal assignments and DELETE, optionally using column = value
- SELECT with column names or *, optional equality WHERE and LIMIT
- BEGIN, COMMIT and ROLLBACK within one workspace

The workspace rejects many affinity conversions. It does not implement joins,
expressions, ordering, indexes, triggers, general constraints, prepared
statement handles or the full SQLite SQL language. The reader preserves real
values as eight big-endian bytes. Real comparisons are unsupported.

`loadSession` imports simple tables only. `saveSession` and `saveSnapshot`
export a valid SQLite-format file with one 4096-byte leaf page per table and
one schema page. The export is limited to 1 MiB and cannot write overflow or
interior pages. The private-file replacement helper **replaces the destination**
and is intended for caller-owned private paths. Export to a separate path.
There is no concurrent writer coordination or crash recovery.

```tj
import "lib/sqlite"

fn main():
    let db=sqlite::newSession()
    let none=[]sqlite::Value{}
    sqlite::execute(db,"CREATE TABLE players (id INTEGER PRIMARY KEY, name TEXT)",none)
    sqlite::execute(db,"INSERT INTO players VALUES (?, ?)",[sqlite::integerValue(1),sqlite::textValue("Ada")])
    let rows=sqlite::querySession(db,"SELECT name FROM players WHERE id = ?",[sqlite::integerValue(1)])
    println(rows[0].values[0].data.decode())
```

## Redis

The loopback-only example accepts binary RESP2 arrays, supports up to 64
connections, and serializes commands through one event loop. Requests are
bounded to 8 MiB per bulk argument and 1024 arguments. It supports a subset of
string, hash, list and set commands, expiration, and basic MULTI/EXEC/DISCARD.
CLIENT SETINFO, SETNAME, GETNAME, ID and HELLO 2 are available. Only database
zero is supported. The server has no authentication and should remain local.

`saveAof` writes a bounded RESP command rewrite for non-expiring keys.
`loadAof` reads the supported rewrite commands into a new database. Both use
the private-file helpers, with a 1 MiB limit. Export replaces the specified
file. The example server does not automatically save or restore data.

RESP3, RDB, full AOF replay, expiry persistence, WATCH, sorted sets, streams,
pub/sub, scripting, replication, clustering, eviction and most Redis commands
remain unimplemented. Slow client writes can delay the single event loop.

## File handles and durability

`dbFileOpen` returns an opaque token that identifies a slot and generation in
the runtime's handle table. The runtime rejects stale tokens even if the
operating system has reused their file descriptors. Closing a pinned handle
invalidates the token immediately and closes the descriptor after the last
running operation finishes. The code that opens a handle owns it.

`dbFileSync` and `dbSyncParent` normally call `fsync` and retry on interruption.
On macOS a drive can retain writes in its cache after `fsync`. Compiling the C
runtime with `-DTJ_DB_FULLFSYNC=1` requests a device-cache flush with
`F_FULLFSYNC` and falls back to `fsync` when the operation is unsupported.
[Apple's file synchronization documentation](https://developer.apple.com/library/archive/documentation/System/Conceptual/ManPages_iPhoneOS/man2/fsync.2.html)

## Qualification

Python's sqlite3 module is used only as a test oracle. Tests check reading
SQLite-generated files at three page sizes, signed rowid boundaries, overflow
records, SQL workspace transactions, SQLite integrity checks and updates of
exported files. Socket tests cover RESP2 pipelines, multiple connections,
transactions and supported commands. Redis has not been qualified against
an upstream Redis server or its full test suite.

After building the TJ compiler, run the examples or the compatibility test
with binaries built from the corresponding example files. See
`tests/db/compatibility.py --help` for its arguments.

## Remaining compatibility work

1. SQLite SQL parser, planner, bytecode execution, type affinity and constraints.
2. SQLite writable B-trees, indexes, page allocation, locking, transactions,
   journaling, WAL and recovery.
3. Redis command and data-type coverage, RESP3, authentication and client tests.
4. Redis RDB/AOF compatibility, expiry, replication and cluster behavior.
5. Differential and fuzz testing against upstream suites, crash testing and
   macOS/Linux/Windows qualification.
