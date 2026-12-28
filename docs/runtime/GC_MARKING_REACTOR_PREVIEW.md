# GC marking and native reactor preview

Based on the Apple Silicon-verified persistent-GC revision. The runtime remains independent of Go: compiled applications use TJ's native non-moving stop-the-world mark/sweep collector and native task scheduler. The Go compiler is retained for Stage 0. Both compiler stages use the same embedded/standalone C runtime. No language-level API or generated-root ABI changes are required.

## Marking

* Collector workers now own bounded LIFO work queues. A shared queue supplies root work and receives batches donated by local workers. Active-worker accounting covers undisclosed local work; termination requires no active workers and no shared work. A winning atomic mark claim is required before any non-atomic object is enqueued. Workers reuse the existing native collector pool.
* Wide conservative allocations resolve candidates in batches of 16, prefetch validated headers, and suppress adjacent aliases before atomic claims. The immutable address index still validates base and interior addresses. A raw integer is never dereferenced as a header.
* `V` boxes have allocation-time exact pointer-word bitmaps for strings, arrays, maps, structs, bytes and bytearrays. Scalar boxes remain atomic. All backing allocations are retained by the relevant pointer fields. Unknown blocks, pointer-vector storage and external/runtime allocations without a certified bitmap retain conservative aligned-word scanning. This is precise **boxed-value metadata**, not a whole-program compiler-generated type/stack-map overhaul. Existing compiler shadow roots are unchanged.
* Low-survival heaps (less than one eighth retained) can rebuild from shard lists rather than compact a tombstoned persistent index and merge an almost entirely fresh suffix. Large index sorts use exact address-bit variation to skip invariant digits and stable 11-bit radix passes. Small sorts retain qsort; persistent high-survival index reuse remains the normal path. Index slots are assigned before tracing and invalidated before storage release. Scratch contraction remains enabled.
* Auto GC selection starts with the previous heap-size/survival heuristic. The timing feedback policy compares mark+sweep elapsed ns/object in logarithmic heap-size and recent-survival buckets. It warms up, samples neighboring worker counts, uses a smoothed estimate, requires a small improvement to favor an alternative, and periodically probes again. Explicit counts bypass tuning; small/low-survival collections can remain serial. This is an adaptive empirical policy, not a guarantee of optimal core counts or real-time pauses. Timing includes worker dispatch overhead. Thread creation failures can reduce actual participants.

## Native I/O wait backend

`TJ_IO_BACKEND=native` selects epoll on Linux and kqueue on macOS for idle lightweight-task workers. The default remains `poll` pending native macOS verification. The native backend is only active for `TJ_ENABLE_FIBERS=1` and actual suspended I/O waits. Each worker owns its event queue and nonblocking wake pipe. Task submissions and synchronization/cancellation wake sleeping reactors without holding the scheduler lock across a kernel wait. Duplicate fd interests are merged for kernel registration; the scheduler confirms readiness through the existing zero-time poll semantics before resuming a task. This preserves duplicate results, ignored descriptors, error/hangup bits, and legacy single-fd semantics. The backend uses level triggering, not edge triggering.

The first implementation registers an idle-epoch snapshot, then removes registrations before resuming tasks. Waits are bounded by the nearest task deadline and a 20 ms safety tick, covering external descriptor-close/reuse cases. Registration errors fall back to poll; queue resets preserve the internal fd number when possible. A snapshot cap protects against excessive registration memory; unsupported or failed initialization falls back to the previous scheduler wait path. Event queues and wake pipes are worker-lifetime resources; full runtime shutdown reclamation is still pending. This is a native **idle wait** backend, not yet persistent per-descriptor dispatch or conversion of every legacy file/DNS/process/GUI operation. Poll remains useful for result confirmation and fallback. Native kqueue execution must be validated on macOS; Linux cannot execute it.

## Controls

| Variable | Default | Meaning |
|---|---|---|
| `TJ_GC_LOCAL_MARK` | 1 | Per-worker queues; 0 uses shared-batch marker |
| `TJ_GC_BATCH_REFS` | 1 | Batched wide-block reference discovery |
| `TJ_GC_PRECISE` | 1 | Certified boxed-value bitmaps; 0 scans boxes conservatively |
| `TJ_GC_ADAPTIVE_INDEX` | 1 | Direct rebuild on low survival; 0 always compacts/merges |
| `TJ_GC_TUNE` | 1 | Measured auto selection; 0 uses prior heuristic |
| `TJ_GC_WORKERS` | auto | Automatic or explicit 1..16 collector workers |
| `TJ_GC_AUTO_MAX_WORKERS` | 8 | Auto worker cap (also bounded by available CPUs) |
| `TJ_GC_PARALLEL_MIN_OBJECTS` | 16384 | Parallel eligibility threshold |
| `TJ_GC_ADAPTIVE` | 0 | Survival-based allocation threshold policy |
| `TJ_RUNTIME_PROFILE` | 0 | GC phases, reuse, and new optimization counters |
| `TJ_IO_BACKEND` | poll | `native`/`auto` or platform-specific `epoll`/`kqueue` |
| `TJ_IO_TRACE` | 0 | Report first actual native wait and fallback |

`TJ GC optimization` reports full-index rebuilds, local scans, shared donations, precise boxed scans, reference batches and timing samples. Counters are cumulative, not unique objects. `index_new` includes reindexed entries during a full adaptive rebuild. Explicit runtime flags are stripped from compiler invocations by the bounded test harness.

## Build and test

```sh
go build -o tjc ./cmd/tjc
sh selfhost/bootstrap.sh
sh scripts/test/test-native-gc-marking.sh
sh scripts/test/test-native-parallel-gc.sh
sh scripts/test/test-native-gc-scaling.sh
sh scripts/test/test-native-reactor.sh
# Optional: previous, bootstrapped persistent-GC tree
sh scripts/test/test-native-gc-compare.sh /path/to/previous/tj-src
sh scripts/test/test-native-gc-marking-bench.sh /path/to/previous/tj-src
```

The new graph ablations keep the same fixture (checksum 8386560). The independent C transient benchmark checks 96 collections, 1,572,864 temporary allocations, one retained anchor, and checksum 1236949794816. The native reactor fixture verifies duplicate interests, ignored fds, EOF, readiness, concurrent allocations, and an actual kernel wait. Its idle benchmark compares aggregate child CPU and drain time across alternating poll/native trials. Default 32 socketpairs, three trials, 350 ms idle interval; use `TJ_REACTOR_TEST_TRIALS=1` for a shorter check. The C unit independently tests wake-pipe readiness and invalid-fd fallback. `TJ_GC_BENCH_TRIALS=1` shortens GC benchmarks. The previous runtime auto comparison can be disabled with `TJ_GC_COMPARE_OLD_AUTO=0` if comparing against an older revision without auto mode.

Focused sanitizer commands:

```sh
TJ_GC_WORKERS=4 TJ_GC_PARALLEL_MIN_OBJECTS=4096 \
TJ_SANITIZER_STRESS_EVERY=1000 TJ_SANITIZER_FIXTURES=native_gc_parallel_test \
sh scripts/test/test-native-sanitizers.sh all
TJ_IO_BACKEND=native TJ_IO_TRACE=1 \
TJ_SANITIZER_FIXTURES='native_poll_many_wait_test native_parked_io_test' \
sh scripts/test/test-native-sanitizers.sh all
```

Then run the standard lightweight, scaling, runtime, and networking regression suites. For opt-in native I/O testing use `TJ_ENABLE_FIBERS=1 TJ_IO_BACKEND=native sh scripts/test/test-native-lightweight.sh` and `TJ_ENABLE_FIBERS=1 TJ_IO_BACKEND=native TJ_GC_WORKERS=auto sh scripts/test/test-hybrid-network.sh`. Some application paths run on the main mutator or use separate native network jobs and therefore do not exercise the fiber reactor; the dedicated reactor fixture proves activation.

## Limits and retirement policy

Keep the previous verified tree for A/B performance measurements. The serial collector, shared-marker opt-out, conservative fallback, pthread scheduler and poll readiness path remain useful for testing and compatibility. No Go runtime was introduced. The old cooperative runtime ABI, unrestricted shared heap mutation, independent scheduler locks, task migration, complete legacy blocking-I/O conversion, persistent event dispatch, full runtime shutdown and leak testing remain separate work. Do not remove their fallbacks until equivalent replacements are validated on all supported platforms.
