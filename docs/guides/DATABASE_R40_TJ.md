# SQL and WAL testing

After bootstrapping, run:

```sh
sh tests/db/run-r40-qualification.sh
```

For a longer run, compile the shared SQL test program and choose the duration:

```sh
./tjc build examples/sqlite_shared_test.tj -O3 -o /tmp/tj-shared
python3 tests/db/wal_sustained_r40.py /tmp/tj-shared --seconds 300 --tj-writers 6 --sqlite-writers 3 --readers 3
```

The workers use separate processes. SQLite readers hold stable snapshots,
writers use separate rows, and a checkpointer attempts online truncation.
The report includes successful operations and retries. Integrity is checked
at the end.

## Benchmark

```sh
./tjc build examples/redis_server.tj -O3 -o /tmp/tj-redis
python3 tests/db/benchmark_r40.py --tj /tmp/tj-shared --tj-redis /tmp/tj-redis
```

Install Redis separately to include its server, then pass
`--redis-server /path/to/redis-server`. An optional `--baseline` path may
point to the R39 compiled shared test program. The default runs three trials
with 1,000 and 10,000 rows and 5,000 WAL-producing updates.

The SQL comparison measures end-to-end TJ subprocesses and materialized
snapshots against a warm Python SQLite connection. It includes process
startup and snapshot loading for TJ. SQLite can optimize COUNT directly.
Writes use WAL mode and full SQLite synchronization. Results depend strongly
on storage and cache state. RESP tests send identical pipelined SET and GET
requests over loopback to each server with persistence disabled. Redis
results are marked unavailable when no reference server is installed.

The indexed pager verifies the checksum of each requested frame using its
preceding checksum. It does not scan untouched frames on every read.
Use the offline recovery path for full WAL validation after a crash.
