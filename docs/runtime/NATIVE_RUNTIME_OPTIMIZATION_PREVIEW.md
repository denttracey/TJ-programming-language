# Native runtime optimization preview

This update builds on the managed parallel runtime preview. No external Go runtime or garbage collector is linked to native applications. The legacy cooperative-token path remains supported.

## Implementation

- The allocation registry uses 64 shards assigned to mutators, with atomic aggregate accounting. Stop-the-world collection walks every shard, preserving the original shadow-root and conservative tracing model.
- Small allocations (up to 256 payload bytes) use 32 KiB thread-local bump slabs in managed parallel mode. Each live allocation and the slab owner hold references to the slab; explicit free, cross-thread free, and GC sweep release individual references. Set `TJ_DISABLE_TLAB=1` for the individual libc allocation path. Slabs can retain unused space while another allocation in the slab remains live.
- Exact object locks in non-moving allocation headers replace hashed stripes. Arrays, maps, struct fields and mutable bytearray operations use these locks. Binary-buffer copies lock both operands in address order and handle aliasing. Both compiler generators emit the updated wrappers. Additional audited immutable/scalar helpers bypass the exclusive runtime gate.
- The native task runtime uses an elastic FIFO worker pool with reusable detached pthreads, bounded by the existing 64-live-task limit. Nested native joins use a GC-aware condition wait and reject cycles; exceptions are propagated and abandoned mutexes are poisoned as before. The Go interpreter and legacy IR retain their previous task semantics.

## Limits

This is not a fully unrestricted parallel heap or an M:N fiber scheduler. The global reader/writer gate still protects unaudited helpers, including recursive formatting and global/network state. Compound read-modify-write operations still require application synchronization. Blocking callbacks retain OS thread stacks; worker growth compensates for blocking. No work stealing, configurable pool size, cooperative cancellation, or general deadlock detection is implemented. Blocking I/O still needs an independent audit. GC remains stop-the-world, and global accounting, GC sorting and the reader/writer gate can remain scaling bottlenecks. No race-freedom guarantee is made.

## Validation

On Linux x86-64, Stage 0 Go tests passed and a new Stage 1 compiler built successfully. The focused regression suite passed with both compilers, testing existing synchronization, shared roots and channels; 100 nested spawn/join cycles; shared bytearray appends; opposing buffer copies; self-extension; forced collection at every safepoint; and a small heap with TLABs disabled. The benchmark checksum matched the original (50225560). Tracing showed four overlapping allocations, four object regions, and a GC barrier with exactly one active collector. See `verification/runtime-opt-focused.txt`, `runtime-opt-bench.txt`, `runtime-opt-regression.txt`, and `runtime-opt-bootstrap.txt` in the verification directory.

The full self-hosting bootstrap was attempted with a 35-second limit and terminated during Stage 2 generation. Stage 2 reproducibility, full networking/GUI/legacy suite, macOS, sanitizer and race-detector verification were not completed for this revision. The baseline integration suite invocation also timed out; the original basic synchronization test and baseline benchmark were independently run successfully. Benchmark times varied considerably in the shared test environment and do not establish multicore speedup. The previous preview's verification files are historical, not results for this revision.

## Reproduce

```sh
go build -o tjc ./cmd/tjc
sh selfhost/build.sh
./tjc build selfhost/compiler_driver.tj -o tjc-stage1
sh scripts/test/test-native-runtime-optimization.sh ./tjc ./tjc-stage1
sh selfhost/bootstrap.sh
sh scripts/test/test-native-runtime-optimization.sh ./tjc ./tjc-stage2-rebuilt
```

For separate slab performance comparisons, build `bench/native_managed_parallel.tj` and run it with and without `TJ_DISABLE_TLAB=1`.
