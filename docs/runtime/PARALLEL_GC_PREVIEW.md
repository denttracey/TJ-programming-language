# Parallel collector development preview

Historical baseline: see [Persistent GC Preview](PERSISTENT_GC_PREVIEW.md) for the current runtime configuration and replacement of the full-rebuild index and per-phase worker creation.

Baseline: native lightweight runtime preview with the Apple Silicon sanitizer and networking results supplied by the project owner. This revision keeps the native non-moving collector, generated shadow frames, Stage 0 bootstrap and native self-hosted compiler. No Go runtime is linked into generated native applications.

## Collector controls

- `TJ_GC_WORKERS=1` (default): serial mark and sweep. Values 2–16 request collector workers; the coordinator participates. This is independent of `TJ_POOL_INITIAL_WORKERS` (application workers).
- `TJ_GC_PARALLEL_MIN_OBJECTS=16384` (default): use parallel mark and sweep only at or above this heap object count, and only with the newer parallel-managed ABI. Smaller heaps and old cooperative-token ABI programs use serial collection.
- `TJ_GC_ADAPTIVE=1`: optional survival-based threshold. The growth allowance ranges from roughly half to twice live bytes, with a minimum allocation budget and overflow checks. Default remains the prior doubling policy. Forced GC stress settings retain their semantics.
- `TJ_GC_TRACE=1`: existing collection statistics plus actual collector worker count on first parallel collection and optional adaptive threshold diagnostics.
- `TJ_RUNTIME_PROFILE=1`: existing counters plus `gc_index`, `gc_roots`, `gc_mark`, `gc_sweep`. These phase timers are nested inside `gc_collect`, not additive to it.

## Implementation and safety

All mutators are parked before collection. The collector constructs a sorted immutable heap index, discovers generated roots, and traces reachable objects. A parallel mark worker claims a batch of pending objects, atomically marks each candidate exactly once, and publishes discovered objects in bounded batches. A mutex and condition variable protect the queue and quiescence detection; a worker flushes its discoveries before dropping its active claim. The root seeding phase is serial. Mark workers join before sweep starts. Sweep workers claim independent heap shards, unlink dead objects and update atomic shard accounting; slab references use the existing atomic release mechanism. All sweep workers join before the mutator barrier is released. No collector-only thread enters a managed frame or allocates managed objects. Thread creation failure falls back to the successfully started workers plus the coordinator. The serial mark/sweep path remains available and shares the index, root logic and sweep implementation.

This is parallel stop-the-world collection, not incremental or concurrent collection. It is deliberately opt-in. Creating temporary native collector threads and the shared mark queue can cost more than they save on small or mostly dead heaps. The index remains serial; profiling found it dominates the short-lived allocation benchmark. Persistent collector workers, index acceleration and adaptive serial/parallel selection are future optimization targets. The old cooperative ABI and pthread fallback remain for compatibility; no legacy code was removed in this revision.

## Validation

Run `sh selfhost/bootstrap.sh`, `sh scripts/test/test-native-parallel-gc.sh`, `sh scripts/test/test-native-lightweight.sh`, and the normal runtime and network tests. The new language fixture retains 4096 nested graph entries across suspended task roots; it checks the live graph and a temporary allocation checksum. The standalone C unit covers cycles, interior roots, atomic leaf semantics and exact reclamation with both ABIs. The test harness validates actual collector worker counts, TLAB on/off, adaptive thresholds and serial/parallel checksums. Existing allocator, language, and networking suites remain relevant, especially with the new opt-in collector flags. See `verification/gc-next-*` for actual Linux test outputs. Cross-assembly checks are not native platform tests.

Focused parallel GC sanitizer command (run separately for asan and tsan):

```
TJ_GC_WORKERS=4 TJ_GC_PARALLEL_MIN_OBJECTS=4096 TJ_GC_TRACE=1 \
TJ_SANITIZER_STRESS_EVERY=1000 TJ_SANITIZER_FIXTURES=native_gc_parallel_test \
sh scripts/test/test-native-sanitizers.sh asan
```

The sanitizer default still tests at every safepoint. The graph fixture uses interval 1000 to avoid creating thousands of native GC worker threads per individual test run. Leak detection remains disabled as shutdown reclamation is incomplete.

## Harness changes

`tests/run_bounded.py` prints commands and elapsed time, clears stress settings for compiler invocations, enforces per-command timeouts, and terminates child process groups. On macOS it attempts to sample a timed-out process before termination. TSan retries are limited to recognized startup mapping collisions. Temporary per-fixture assignments in the sanitizer and lightweight harness are scoped to subshell functions. The network, GC, optimization and scaling shell harnesses also use bounded direct compilation. `TJ_COMPILE_TIMEOUT` and `TJ_TEST_TIMEOUT` configure the limits for the affected commands. Internal compilation in some Python fixtures and bootstrap subprocesses still needs an independent audit; not all repository scripts are bounded yet.

## Compatibility cleanup plan

The current code generators emit `tj_parallel_enable()` and the parallel runtime wrappers only when tasks or synchronization calls are present. Ordinary serial programs (including some compiler and network fixtures) still use the cooperative/non-parallel runtime path. This is not wholly dead code. Before removing the token and duplicated allocation paths, both compilers must emit a unified managed ABI for all programs and the serial-program performance and bootstrap tests must pass. The already-linked standalone native executables can remain usable independently of that future cleanup. Keep one-worker collection as a supported mode, even after parallel GC is promoted. Keep Stage 0 as a bootstrap/recovery compiler; do not confuse that with a Go runtime dependency in generated applications.

For repeatable collector comparisons, run `sh scripts/test/test-native-gc-scaling.sh` on an otherwise idle machine. It fixes application workers and graph work, varies collector workers, validates checksum and actual parallel worker count, and prints phase medians. Set `TJ_GC_BENCH_TRIALS=1` for a short smoke run.
