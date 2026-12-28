# TJ managed parallel runtime preview

**Historical baseline:** this document describes the earlier revision. See [native runtime optimization preview](NATIVE_RUNTIME_OPTIMIZATION_PREVIEW.md) for the updated allocator, object locks, task pool and current verification status.

Newly generated programs containing `spawn` or the synchronization builtins automatically enable the multi-mutator runtime. Normal programs do not need environment overrides. The native GC remains TJ-owned and non-moving. The old execution token is retained for previously generated IR.

## Runtime model

Registered threads have independent compiler shadow roots and exception state. A collector requests a stop-the-world barrier at generated safepoints and waits until all other active mutators have parked. Blocked join, mutex and channel operations park with stable roots. Scalar-only certified functions also park their roots while computing. Allocation metadata is protected by a heap mutex; allocation itself can overlap. A reader/writer runtime gate and 64 object-lock stripes permit concurrent array/map/struct access on distinct objects. General helpers retain exclusive runtime protection. Individual object operations are synchronized, but compound shared read-modify-write sequences need an application mutex. Atomics use C11 atomic integers with synchronized handle lookup. No external GC or Go runtime is linked into native programs.

## Synchronization API

All handles are integers, explicitly destroyed after use. The resource table holds up to 128 live synchronization handles. Task handles and synchronization handles have separate numeric ranges. Mutexes are nonrecursive and are poisoned if a worker exits while owning one. Atomics use signed 64-bit wrapping addition and `atomicAdd` returns the new value.

- `mutexCreate() -> int`, `mutexLock(id) -> bool`, `mutexUnlock(id) -> bool`, `mutexDestroy(id) -> bool`
- `atomicInt(initial) -> int`, `atomicLoad(id) -> int`, `atomicAdd(id, delta) -> int`, `atomicStore(id, value) -> bool`, `atomicDestroy(id) -> bool`
- `channelCreate(capacity) -> int` (0 for rendezvous; maximum 4096)
- `channelSend(id, value) -> bool`, `channelReceive(id) -> any`, `channelReceiveInt(id) -> int`, `channelReceiveString(id) -> string`
- `channelClose(id) -> bool`, `channelDestroy(id) -> bool`

Channels carry references, not deep copies. Queued values are collector roots. Closing wakes blocked senders/receivers; buffered values can still be drained; receive on closed empty channel and send on closed channel raise errors. Destroy requires a closed, drained, idle channel. Join remains main-thread-only. The Go interpreter uses cooperative stackful fibers with only one VM owner; it is not a parallel interpreter. Native compiled code uses pthreads independently of Go.

## Verification

Run `sh selfhost/bootstrap.sh`, `sh scripts/test/test-native-managed-parallel.sh`, `sh scripts/test/test-native-parallel.sh`, `sh scripts/test/test-language-runtime.sh`, `sh scripts/test/test-native-gc.sh`, and `sh scripts/test/test-native-bytearray.sh`. The new script builds both native stages, runs ordinary and three forced-GC iterations, verifies overlap and GC barrier traces, benchmarks three times per stage, and runs interpreter task/channel tests. See `verification/managed-*.txt` for Linux results. Stage-2 self-rebuilt IR and linked binaries matched. Focused native runtime sanitizer and interpreter race-detector tests passed. The whole GUI/networking/legacy test suite and macOS validation have not been rerun for this exact preview.

The independent managed-object benchmark (5000 iterations per worker) demonstrates real overlapping allocations and object operations but remains slower in parallel due to shared allocator, object-gate and GC costs. Scalar parallelism is separately verified. General blocking I/O helpers may still hold exclusive runtime access or delay GC until they return. This is a development preview, not a production concurrency safety proof; lightweight native scheduling, broader synchronization primitives, and further allocation/GC scaling remain future work.
