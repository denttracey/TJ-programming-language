# R37 database guide

## Qualification

From the source root, with Go, Clang and Python 3 available, run

```sh
TJ_COMPILER_R25_GRAPH=1 bash scripts/bootstrap/bootstrap.sh -O0
sh tests/db/run-r37-qualification.sh
sh tests/db/run-pager-qualification.sh
sh tests/db/run-r36-qualification.sh
sh tests/db/run-qualification.sh
```

The R37 script checks both compilers against SQLite's Python binding,
exercises a live SQLite WAL, and profiles 1,000- and 10,000-row workloads.
The RSS high-water value is cumulative across child processes on the host.
Runtime profiling changes the timing overhead.

## SQLite writes

The pager directly repacks a table leaf for a single insert or delete when
the table has no secondary indexes and the involved records fit locally.
It can split a leaf under a leaf root or a single interior root. Empty
non-root leaves, deeper trees, indexed changes, overflow records and larger
batches use the bulk builder. The application still materializes tables in
memory. This is not a general incremental B-tree implementation.

## Shared WAL snapshots

`wal::sharedSnapshot(path)` reads an already initialized Unix SQLite
WAL-index using shared locks and returns a materialized `sqlite::TreeState`.
It validates the index headers and WAL checksums. It fails if the index is
missing, changing, unsupported or lacks an available read mark. Retry by
opening a fresh snapshot. The API requires access to the database and its
sidecars, and currently opens them with read/write permissions.

```tj
import "lib/sqlite"
import "lib/sqlite_wal"

fn main():
    let state=wal::sharedSnapshot(arg(0))
    let rows=wal::querySnapshot(state,"SELECT COUNT(*) FROM items",[]sqlite::Value{})
    println(rows[0].values[0].integer)
```

Shared WAL-index writes, recovery coordination and concurrent external
SQLite writers with TJ writes remain unimplemented. TJ writes retain the
exclusive main-file lock and must wait for other SQLite connections to
release it. Do not open the same files through another API in the same
process while a TJ store is open. POSIX process locks can be released by
closing another descriptor. Use disposable copies.

## SQL

Use `sqlite::querySession`, `wal::querySnapshot` or `sqlite::queryRel`
for relational queries. One `INNER JOIN` or `LEFT JOIN` with an equality
condition is supported, with optional WHERE, GROUP BY, projected ORDER BY
and LIMIT. Aggregate inputs for SUM and AVG must be integers. AVG returns
an IEEE-754 real value. General expressions, multiple joins, subqueries,
HAVING and full SQLite type coercion remain pending. Joins materialize
matching rows and are limited to one million rows.

## Redis

Expiration uses Unix millisecond timestamps. AOF rewrites include PEXPIREAT
so a restart preserves the original deadline. The bounded AOF still has a
1 MiB limit. GETEX, EXPIREAT, PEXPIREAT, EXPIRETIME and PEXPIRETIME are
available. HSCAN and SSCAN use sorted offset cursors and support MATCH and
COUNT. HSCAN also supports NOVALUES. RESP3 INFO returns a verbatim text
reply with limited server and keyspace sections. Full Redis command and
RESP3 coverage remains unfinished.

## Profiling

The benchmark runs with `TJ_RUNTIME_PROFILE=1` and reports GC timings,
allocation requests, requested payload bytes and peak RSS. It includes
seeding, one insert and ten count queries. The workload is small and does not
represent general database throughput. macOS and Windows shared-lock
qualification remains outstanding.
