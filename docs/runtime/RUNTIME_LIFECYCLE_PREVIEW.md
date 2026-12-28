# Runtime lifecycle preview

Based on the Mac-validated runtime coordination preview. This is a development preview, not a complete native runtime rewrite.

## Changes

* High-survival heap index: immutable address keys for tombstones, nonzero index-position hints, validated fallback binary search when reclaiming moved entries. Retained headers need not be rewritten during high-survival merges. The collector remains stop-the-world.
* Quiescent normal-return shutdown joins scheduler, blocking-I/O and GC helper workers; releases reactor descriptors, native task stacks, heap, synchronization records, collector workspaces and cached transfer handles. The stop flag and wake epoch prevent missed worker shutdown notifications. Active tasks, active network jobs, active frames or a busy writer cause cleanup to be skipped; this is NOT cancellation or structured concurrency. Third-party libraries remain loaded until OS exit. Cleanup is not a restartable runtime API.
* Console print snapshots and offloaded web-seed SHA-1/disk operations, synchronous HTTP multi waits, and asynchronous batch poll waits release the managed writer gate. Async batch ownership is held across suspension. Other foreign/console paths and in-flight cancellation remain unfinished.
* Both compilers exempt audited immutable byte and hex/hash operations from the writer gate. Mutable bytearrays and compound shared operations still require existing protection. `TJ_UNIFIED_RUNTIME=1` at compile time opts taskless code into the existing parallel ABI. The normal taskless ABI stays unchanged. This is not full ABI unification or precise compiler liveness metadata.
* Default `TJ_ENABLE_FIBERS=auto` (unset) uses lightweight tasks on supported targets in parallel-managed applications. `TJ_ENABLE_FIBERS=0` retains pthread fallback. Default `TJ_IO_BACKEND=auto` uses native epoll/kqueue where supported, with `poll` explicit fallback. `TJ_MIGRATE_FIBERS=1` remains explicit-yield-only and opt-in. Native Mac validation is outstanding for this revision.
* Full legacy gate removal, migration at other suspension boundaries, compiler precise heap/stack liveness metadata, escape analysis and general optimization are deferred; no unsafe compatibility removal.

## Tests

`sh scripts/test/test-native-runtime-lifecycle.sh` tests stale hints, reclamation, quiescent idempotent shutdown, ASan/UBSan and LSan when supported, opt-in parallel ABI, immutable operations and default execution. `TJ_SHUTDOWN_TRACE=1` reports cleanup or skip reason. Use `TJ_LIFECYCLE_SANITIZE=0` to omit the white-box sanitizer runs. LSan is not supported by all Apple Clang builds; the harness probes support.

Final Linux verification: both compiler stages passed normal generated conformance (24 cases) and O1 Stage 2 reproducibility; O3 bootstrap interrupted during linking. Both stages passed coordination, GC matrix, reactor matrix, lifecycle, immutable operation checks. Lifecycle ASan/UBSan with LeakSanitizer passed all three modes. Thirty consecutive native shutdown stress runs passed after the wake fix. Combined generated-program ASan matrix was interrupted; two fiber graph runs and three separate pthread graph ASan/UBSan/LSan runs completed, not a complete sanitizer matrix. No final TSan matrix. Network async HTTP and native binary I/O passed, O1 full clients passed webseed, multifile-webseed and hybrid. Full O3 client compile interrupted, full network suite and full leak coverage not completed.

## Benchmarks

Paired fixed graph, identical Stage 0 LLVM IR, Linux, 365 collections, checksum 8386560, three alternating trials per mode. See verification/lifecycle-index-final.log and lifecycle-index-persistent.log (benchmarked just before the final shutdown wake-only change). Previous coordination -> new index: 58.99 -> 33.14 ms (1 worker), 55.06 -> 32.53 ms (4). End-to-end 714.41 -> 739.47 ms, 474.78 -> 449.83 ms. Original persistent baseline comparison: 89.86 -> 31.96 ms and 78.65 -> 33.53 ms. These are Linux measurements; original Apple Silicon regression must be compared again. Transient 96 collections, 1,572,864 allocations, 5 trials: 45.941 -> 45.300 ms total, index 13.064 -> 12.498 ms. Reclamation may cost more when hints are stale. Benchmark timings vary by workload.
