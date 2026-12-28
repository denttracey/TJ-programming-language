# TJ runtime optimization and endgame scheduling — development preview

This revision is based on `tj-src-runtime-optimization-preview.zip`. The previous revision's macOS bootstrap and runtime checks were supplied by the user; they do not constitute verification of this new revision.

## Changes

- The BitTorrent selector gives unrequested blocks priority over duplicate endgame blocks. Started pieces are preferred when they have an unrequested block, otherwise rarest-first and the rotating cursor apply. Duplicate ownership remains available as a fallback. The existing two-peer mock fixture and new direct regression assertions check both unique-first and duplicate fallback.
- Heap statistics are cache-line-separated by shard, removing global atomic read-modify-write accounting from parallel allocation. Threshold checks sample the shard totals after 64 small allocations or immediately for allocations >= 4096 bytes. GC obtains exact counts while the world is stopped; forced-collection mode still checks on its requested polling schedule. This is batched/sharded accounting, not a fully thread-local heap.
- Both compiler backends emit parallel wrappers for binary operations, truth/unbox-bool conversion, and readable TCP polling. Immutable operations bypass the global writer gate. Mutable bytearray truth checks lock the bytearray itself, including values returned by typed field/index access. Legacy graph-traversing helpers still retain the writer gate. Per-object locks are not removed.
- Native workers have individual deques, owner-LIFO and thief-FIFO, protected by a shared pool metadata mutex. `TJ_POOL_INITIAL_WORKERS` sets an initial count (1–64); the pool may grow to compensate for blocking callbacks. It is not a hard cap. Tasks retain OS-thread stacks while blocked; cancellation and stackful lightweight suspension are not implemented.
- Single-descriptor `tcpPollReadable` in parallel programs copies its scalar arguments, parks the managed mutator during the OS wait, and resumes before allocating the result. Other blocking I/O helpers are not yet converted.
- `TJ_RUNTIME_PROFILE=1` reports cumulative timings on stderr for writer/reader/object/shard acquisition, GC barrier and collection, and parked I/O. These are aggregate elapsed times across threads, not CPU time or mutually exclusive wall-clock percentages. Profiling changes timings; do not use profiled runs as normal benchmarks.
- `scripts/test/test-native-runtime-scaling.sh` measures three runs at each of 1,2,4,8,16 tasks, with 20,000 total iterations and matching serial chunks. Checksums vary by chunk size because the worker's loop restarts at zero; serial and task checksums must agree within each run.

## Verification in Linux environment

- Go unit tests and Stage 0/Stage 1 builds passed.
- Focused runtime optimization suite passed using both compilers, including forced GC, TLAB-disabled runs, actual stealing, and parked polling.
- Two-peer integration, advanced scheduling and asynchronous HTTP regression groups passed on Stage 0 and Stage 1. The longer networking command timed out during the tracker-timeout group; remaining groups were not run in that command.
- ASan/UBSan: four focused concurrency fixtures passed under forced GC (leak detection disabled because the runtime retains process-lifetime state).
- TSan: four focused fixtures passed under forced GC after supplying this environment's Swift libdispatch and BlocksRuntime libraries. These are focused checks, not exhaustive race-freedom proof.
- Scaling script completed for both compilers. The container CPU quota is four CPUs, so 8/16 tasks do not establish corresponding physical-core scaling. Speedup is not consistent across all task counts.
- No fresh Stage 2 bootstrap or macOS test was completed in this revision.

## Test on macOS or Linux

```sh
go build -o tjc ./cmd/tjc
sh selfhost/bootstrap.sh
sh scripts/test/test-native-runtime-optimization.sh
sh scripts/test/test-native-runtime-scaling.sh
sh scripts/test/test-native-managed-parallel.sh
sh scripts/test/test-network-regression.sh block-download
sh scripts/test/test-network-regression.sh scheduling
sh scripts/test/test-network-regression.sh
sh scripts/test/test-hybrid-network.sh
```

To inspect profiler output:

```sh
./tjc-stage2-rebuilt build bench/native_managed_parallel.tj -o tj-managed-bench
TJ_RUNTIME_PROFILE=1 ./tj-managed-bench 5000 4
```

For partial bootstrap testing, `TJ_REGRESSION_COMPILER0` and `TJ_REGRESSION_COMPILER2` override the two compiler paths used by the networking regression driver; the default remains Stage 0 and rebuilt Stage 2. Logs for this revision are in `verification/runtime-next-*.txt`.

## Remaining work

Complete Stage 2 and macOS revalidation, finish the full networking suite, further audit multi-object operations and blocking I/O, replace shared scheduler deque metadata with independently synchronized deques if profiling justifies it, and implement cooperative cancellation and resumable tasks. Do not remove the legacy writer gate before proving that every remaining helper has adequate synchronization.
