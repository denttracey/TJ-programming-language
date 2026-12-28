# SQLite pager and WAL in TJ

R35 adds a bounded SQLite file-format implementation in `lib/sqlite.tj` and
`lib/sqlite_wal.tj`. The database algorithms are written in TJ. Native runtime
built-ins provide file I/O, synchronization and operating-system locks. No
SQLite library is linked. Python's standard SQLite binding is used only by the
qualification tests as an independent oracle.

## Try it

Build the compiler and run the qualification script from the source root.

```sh
TJ_COMPILER_R25_GRAPH=1 bash scripts/bootstrap/bootstrap.sh -O0
sh tests/db/run-pager-qualification.sh
```

The example creates a new database and uses a transaction. The create operation
refuses to replace an existing file.

```sh
export TJ_PATH="$PWD" TJ_COMPILER_BACKEND=strict TJ_COMPILER_R25_GRAPH=1
./tjc build examples/sqlite_wal_test.tj -O3 -o /tmp/tj-wal-demo
demo_dir=$(mktemp -d)
 /tmp/tj-wal-demo init "$demo_dir/demo.db"
 /tmp/tj-wal-demo mutate "$demo_dir/demo.db"
 /tmp/tj-wal-demo read "$demo_dir/demo.db"
```

## API

Import `lib/sqlite` and `lib/sqlite_wal`. Use `wal::create(path)` for a
new database or `wal::open(path)` for a supported existing database. Always
call `wal::close(store)` in a finally block. A store holds an exclusive
main-file lock for its lifetime.

```tj
import "lib/sqlite"
import "lib/sqlite_wal"

fn main():
    let store=wal::create(arg(0))
    try:
        let tx=wal::begin(store)
        let none=[]sqlite::Value{}
        wal::execute(tx,"CREATE TABLE items (id INTEGER PRIMARY KEY, name TEXT)",none)
        wal::execute(tx,"INSERT INTO items VALUES (?, ?)",[sqlite::integerValue(1),sqlite::textValue("apple")])
        wal::createIndex(tx,sqlite::IndexSpec{name:"idx_items_name",table:"items",columns:["name"],unique:true})
        wal::commitTransaction(store,tx)
        let ids=wal::lookup(store,"idx_items_name",[sqlite::textValue("apple")])
        println(len(ids))
    finally:
        wal::close(store)
```

Use `wal::query(tx,sql,params)` for the supported SELECT subset,
`wal::execute` for supported mutations, `wal::dropIndex` to remove an
explicit index and `wal::rollback` to discard a transaction. Transactions
are tied to the store revision. `wal::prepare` syncs a committed image to the
WAL and `wal::checkpoint` copies it to the main file. Normal
`wal::commitTransaction` performs both. After a successful prepare, closing
the store leaves the committed WAL for recovery on reopen.

## Storage and safety limits

- The writer rebuilds complete B-trees and the full image in memory on commit.
  It supports rowid tables, overflow pages and ascending BINARY indexes on
  integer, text, blob and null values. Real index keys, expression, partial,
  descending and custom-collation indexes are unsupported.
- The pager requires 4096-byte pages, UTF-8, WAL mode and no auto-vacuum.
  The image limit is 65,536 pages (256 MiB). Available memory can impose a
  lower practical limit. The SQL workspace supports a restricted grammar.
  Views, triggers, generated columns and full SQLite SQL compatibility remain
  unfinished.
- WAL frames and checksums are validated on recovery. The WAL is synced before
  replay and the main file before WAL truncation. An invalid WAL header is
  rejected. A torn uncommitted tail is ignored. Keep the main file and its
  sidecars together during backup and recovery.
- The lock is exclusive and nonblocking. Concurrent readers and writers,
  SQLite shared-memory coordination, busy timeouts and general multi-process
  WAL interoperability remain unimplemented. Do not open the same database
  through another API in the same process while a store is open. POSIX
  process-scoped locks can be released by closing another descriptor.
- Use disposable copies for testing. This preview has not been qualified for
  production data, power-loss behavior on all filesystems, macOS or Windows.
  The native file bridge currently targets POSIX systems.
