# TJ runtime coordination preview

This revision builds on GC_REACTOR_FIX_PREVIEW.md. The existing language ABI,
non-moving collector, compiler-generated roots, Stage 0 bootstrap, and native
compiled application format remain in place. It is a development preview.

## Changes

* Medium-sized new-object suffixes (128–4095 pointers) use eight-bit radix
  passes, rather than a comparison sort or the larger 2048-bin workspace.
  Large suffixes retain the eleven-bit radix path; the persistent index and
  explicit-free invalidation invariants are unchanged.
* Native epoll/kqueue workers retain sorted descriptor-interest registrations,
  apply incremental changes, deduplicate duplicate descriptors, and dispatch
  readiness to each suspended interested task. Ordinary notifications need
  no confirming syscall; exceptional notifications, fd lifecycle changes,
  timeouts and unsupported descriptors retain a bulk poll/fallback. Periodic
  refreshes cover externally closed/reused descriptors. Initial readiness
  checks and some scheduler probes remain, so this is not a poll-free runtime.
* Each worker deque has its own lock. The shared sleep/wake/growth lock is
  retained for scheduler coordination, and no native wait holds that lock.
* Parallel-managed text/binary/random-access files, filesystem metadata,
  directory creation, console input, subprocess waits, DNS/connect, legacy
  socket send/receive, UDP exchange and synchronous HTTP(S) transfer paths
  park/release the writer gate around OS operations. Fiber socket I/O uses
  per-call nonblocking operations and readiness waits where supported; other
  blocking calls use unmanaged snapshots and bounded native helper workers.
  Main-thread/pthread fallback callers park their own mutator. Some specialized
  seed-batch disk/HTTP paths, stdout and desktop GUI operations remain synchronous. A
  running blocking OS operation cannot generally be cancelled by TJ; its job
  and input buffers must survive until completion. Concurrent access to the
  same external file/socket requires application-level synchronization.
* Synchronization handles are dynamically allocated records in 256 hash
  buckets, with stable addresses, monotonically increasing IDs and explicit
  destruction. The bucket count is not a handle limit. Buffered channel
  entries are still GC roots. Atomic operations use independent bucket locks
  and no compiler-generated global writer guard. Task completion walks only
  its own held-mutex list. Mutex/channel/publication helpers and the old
  cooperative ABI still require their existing runtime guards. Complete gate
  removal is not attempted in this preview.
* Explicitly yielding fibers can optionally migrate. TLS-dependent setup and
  teardown are separated from the suspended call frame, per-task error/errno,
  mutator ownership and root frames are restored, and queue publication
  synchronizes the handoff. Suspended IO, foreign calls and synchronization
  waits remain pinned. A logical TJ mutex can be held across a yield. Full
  arbitrary migration and macOS sanitizer verification remain outstanding.

## Runtime options

* `TJ_ENABLE_FIBERS=1` — enable native stackful fibers (unchanged opt-in).
* `TJ_IO_BACKEND=native` — enable epoll on Linux or kqueue on macOS (default
  remains portable poll). `TJ_IO_TRACE=1` confirms native waits.
* `TJ_MIGRATE_FIBERS=1` — opt in to migration at explicit `taskYield()` only;
  requires fibers. `TJ_PARALLEL_TRACE=1` reports actual migration.
* `TJ_BLOCKING_WORKERS=4` — maximum lazy blocking helper pool size (1–16).
  Helpers do not execute managed code and are not additional app workers.

## macOS validation

Back up the verified previous source tree before installing this source-only
archive. Rebuild all compiler stages locally:

```sh
go build -o tjc ./cmd/tjc
sh selfhost/bootstrap.sh
sh scripts/test/test-native-runtime-coordination.sh
sh scripts/test/test-native-reactor.sh
sh scripts/test/test-native-gc-marking.sh
sh scripts/test/test-native-parallel-gc.sh
sh scripts/test/test-native-gc-scaling.sh
```

Compare to both previous backups (substitute actual directory names):

```sh
TJ_GC_BENCH_WORKERS='1 4' TJ_GC_BENCH_TRIALS=5 sh scripts/test/test-native-gc-compare.sh ../tj-src-backup-gc-reactor-fixed-YYYYMMDD-HHMMSS
TJ_GC_BENCH_WORKERS='1 4' TJ_GC_BENCH_TRIALS=5 sh scripts/test/test-native-gc-compare.sh ../tj-src-backup-persistent-gc-YYYYMMDD-HHMMSS
```

```sh
TJ_MIGRATE_FIBERS=1 TJ_SANITIZER_STRESS_EVERY=100 \
 TJ_SANITIZER_FIXTURES='native_dynamic_sync_test native_migration_test native_blocking_io_test' \
 sh scripts/test/test-native-sanitizers.sh all
TJ_IO_BACKEND=native TJ_IO_TRACE=1 \
 TJ_SANITIZER_FIXTURES='native_poll_many_wait_test native_parked_io_test' \
 sh scripts/test/test-native-sanitizers.sh all
TJ_IO_BACKEND=native sh scripts/test/test-native-lightweight.sh
TJ_IO_BACKEND=native TJ_MIGRATE_FIBERS=1 sh scripts/test/test-native-lightweight.sh
sh scripts/test/test-native-runtime-scaling.sh
TJ_ENABLE_FIBERS=1 TJ_IO_BACKEND=native sh scripts/test/test-network-regression.sh
TJ_ENABLE_FIBERS=1 TJ_IO_BACKEND=native sh scripts/test/test-hybrid-network.sh
```

## Linux verification and limitations

The `verification/coordination-*.log` files contain current-revision results.
Older verification files in this source tree are historical, not new passes.
The normal bootstrap wrapper was interrupted during its O3 link. Stage 1
emitted Stage 2 IR; Stage 2 emitted byte-identical IR; identical O1 links
using the final runtime produced byte-identical Stage 2 binaries. The 24-case
compiler conformance corpus passed. Go unit tests, the focused dynamic handle,
blocking I/O and migration tests, both reactor matrices, both parallel GC
matrices, and selected native networking groups passed. The new three-fixture
sanitizer matrix (dynamic handles, migration, blocking I/O) passed 18
ASan/UBSan and 18 TSan configurations, with Stage 0 TSan split into two runs.
Full native lightweight, all network groups, all original sanitizer fixtures,
leak testing and native macOS execution are not established by these results.

Final paired fixed-work GC runs (identical emitted graph IR, O2 links, three
alternating trials, 316 collections, checksum 8386560) reduced indexing time
from 81.35 to 77.67 ms (one GC worker), and 99.47 to 90.67 ms (four GC workers).
Repeat: 82.94 to 77.21 ms and 102.53 to 94.09 ms respectively. End-to-end serial
execution varied between trials. This is an incremental Linux improvement,
not evidence that the earlier Apple Silicon indexing regression is fully fixed.

The Linux Stage 2 reactor benchmark (32 socketpairs, three trials) reported
poll/native child CPU 21.85/10.87 ms (one worker) and 42.08/24.60 ms (four
workers). The separate old/new native reactor comparison was mixed: old/new
11.12/14.02 ms (one worker) and 26.36/24.46 ms (four workers). All checked
payloads matched. No claim of universal speedup is made.
