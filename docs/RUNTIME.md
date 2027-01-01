# Native runtime memory and synchronization contract

This specifies the supported programming discipline, not a proof of the C runtime or a new relaxed-memory implementation. It applies equally to fibers and pthread-backed tasks.

## Execution and collector modes

The native runtime has serial execution, a legacy cooperative-token path, and registered parallel mutators. Pthread tasks and lightweight fibers use registered mutator state; fiber roots remain visible while parked or migrated. Thread-local allocation buffers are an allocation optimization, not separate heaps. The collector coordinates a stop-the-world safepoint rendezvous before tracing. The collector does not scan the C stack or arbitrary CPU registers.

The full collector is nonmoving mark/sweep. The generational collector is also nonmoving and uses a nursery, promotion and remembered sets to avoid scanning all old objects on every minor collection. Major collection visits the full reachable graph. Compiler shadow frames, registered task roots and explicitly retained runtime references form the root set. Known managed layouts support typed tracing; unknown pointer-bearing objects conservatively trace aligned words. A precise root slot does not imply every heap object has a precise layout. The Go VM is a separate frozen reference implementation using Go's collector.

GC barriers, object locks and ownership fast paths protect runtime bookkeeping, not unsynchronized application-level transactions. Foreign code must use the documented native boundary and retain managed buffers explicitly; arbitrary foreign pointers are not roots. A parked task must publish its root state before blocking. GC stress and sanitizers qualify representative executions, not every possible interleaving.

## Program order and shared memory

Within a task, ordinary program order determines observable effects subject to compiler transformations preserving language behavior. Immutable values can be shared for reading. Mutable objects, including explicit closure `CaptureCell[T]` objects, remain references; `let` prevents rebinding, not mutation of the referent. Sharing references does not itself establish synchronization. Object guards and GC barriers are internal safety mechanisms, not transaction boundaries. A compound read-modify-write needs explicit synchronization.

## Supported synchronization boundaries

- Successful `mutexUnlock` followed by successful acquisition of that same mutex by another task is the supported release/acquire boundary for protected accesses. The runtime's synchronization operations are coordinated by the native writer guard; mutex ownership is tracked per mutator. Unlock by a non-owner or recursive acquisition fails; a mutex abandoned by an exiting owner is poisoned. A poisoned mutex is not a successful acquire.
- A successful channel send publishes its value; the matching successful receive obtains that reference. Writes sequenced before publication are intended to be visible after receipt. For exclusive ownership handoff, stop using the object concurrently after sending. A successful buffered send need not wait for reception. Close, cancellation and failed send/receive are not substitutes for successful handoff.
- A successful task join establishes completion of the joined task before the caller uses its result. The joined task's error is propagated; cancellation is not itself a join.
- `atomicLoad`, `atomicStore`, and `atomicAdd` act on integer atomic handles. The current native implementation uses C atomic operations without explicit memory-order arguments (sequential consistency) under per-bucket locks; `atomicAdd` returns the updated integer, using wrapping arithmetic. The API does not expose relaxed orders or promise lock-free operation. Do not use an unrelated atomic as a replacement for a mutex protecting compound state. Handle destruction must not race with use.

## Data-race discipline

A conflict is two accesses to the same mutable location, at least one a write. Programs must order conflicting accesses by task program order or synchronization, or use the appropriate atomic operation for an atomic location. This includes closure capture fields. No deterministic result is specified for an unsynchronized conflict. GC reachability and publication do not establish arbitrary user-data synchronization. No scheduler fairness, lock-free progress, or cleanup on arbitrary cancellation is guaranteed. The above boundaries are the intended API contract; cross-platform sanitizer and litmus-test qualification remains necessary. A complete formal memory model and compiler proof remain open.

## Runtime source, allocation and scheduling

Native executables link the C runtime; no Go runtime or VM is required. Edit ordered fragments, not the generated amalgamation/embedded copy; see [compiler maintenance](COMPILER.md). Objects retain a managed representation at dynamic boundaries. Typed primitive locals and eligible private aggregates can avoid boxing; precise root slots, traced reference layouts, remembered writes and synchronized task publication protect reachability. Conservative layout scanning remains a fallback, not C-stack scanning. GC frames must be live at allocations, calls, parking and exception exits. No new memory model is implied by compiler optimization. Strict typed buffer length, reserve, append, consume, read/write offsets and typed map lookup defaults/keys avoid managed integer temporaries; map entries and dynamically typed values still use the managed ABI. Small ordinary reference arrays (1–32 slots, compact mode) share an allocation with their traced payload and detach on growth. Immutable byte sources do not require pair locks; mutable sources and published destinations remain guarded.

Strict native lowering returns `len` and the checked internal sequence-length operation as unboxed `i64` results. The boxed ABI remains available at dynamic boundaries. Mutable arrays, maps and bytearrays retain their existing read guards; the length is copied into a scalar before releasing the guard, and any required boxing happens afterward. Immutable text/bytes and values with no length do not acquire redundant object guards. When unboxed arrays are enabled, the first typed scalar append to an empty boxed array can establish scalar storage without allocating a temporary box. Mixed or boxed storage still receives managed values and normal remembered writes. These optimizations do not change collection thresholds, root lifetimes, application synchronization or the meaning of `len` (including Unicode code-point counting).

The nonmoving full collector is the base application default; generational collection is opt-in except where the compiler's workload policy explicitly selects it. Nursery and remembered sets, promotion, full major tracing, worker registration and stop-the-world coordination use the same managed heap. Nursery-only reclamation never frees old objects. TLABs, co-allocated headers/slots, immutable scalar caches and adaptive scheduling are implementation optimizations; do not assume separate worker heaps, deterministic pause bounds or automatic thread safety.

| Runtime setting | Meaning |
|---|---|
| `TJ_GC_MODE=full\|generational` | Choose collector |
| `TJ_GC_PROMOTION_AGE` | Survived collections to promote (default 2, bounded 1–255) |
| `TJ_GC_MAJOR_INTERVAL` | Minor collections before major (default 8) |
| `TJ_GC_NURSERY_BYTES` | Young-payload budget (base default 2 MiB; compiler policy may choose 32 MiB) |
| `TJ_GC_NURSERY_ADAPTIVE` | Experimental adaptive nursery policy |
| `TJ_GC_WORKERS` | Worker selector, including auto; base fallback 1 |
| `TJ_GC_STRESS_EVERY` | Forced collection interval; 0 disables stress |
| `TJ_RUNTIME_PROFILE=1` | Allocation, GC and runtime counters |
| `TJ_ENABLE_FIBERS` | Enable/disable supported native fiber scheduling |

Specify these explicitly when comparing runs. Compiler worker policy may choose different collector/worker defaults; measure actual admitted workers and collection mode. Keep both collectors qualified; do not change defaults based solely on a benchmark.

Mutable module-global slots initialize before entry and remain rooted. Slot reads/writes are protected individually, not compound updates. A synchronized handoff publishes references; after sending exclusively owned state, do not mutate it concurrently. Start synchronization resources before tasks and destroy only after joining all users. A `finally` block can release a mutex on ordinary exceptions; cancellation is not a guarantee of arbitrary cleanup.

```tj
import "native/concurrency"
var counter: int = 0

fn increment(lock: int):
    mutexLock(lock)
    try:
        counter += 1
    finally:
        mutexUnlock(lock)

fn main():
    let lock = mutexCreate()
    increment(lock)
    println(counter)
    mutexDestroy(lock)
```

Phase 5 ordinary compact-mode immutable byte copies/concatenations and
small mutable buffers coallocate their payload; mutable buffers detach on
growth. Checked `extendRange` appends directly with unboxed integer spans
in strict lowering, retaining object locks for mutable shared buffers.
Internal immutable fusion helpers additionally preserve the slice diagnostic
before checking the destination, copy slice-to-string spans directly, and
allocate the final three-part string or bytes concatenation without an
intermediate object. Explicit span append still has its own diagnostic.
Allocation failure timing may differ when an intermediate allocation is
removed; collector policy, locking for shared buffers, and publication
barriers remain unchanged.
The ordered map uses backward-shift probe deletion and periodic stable
compaction; removed key/value roots are cleared immediately and sparse
capacity is reclaimed. Collector policy and publication barriers are
unchanged.

## Native file, binary and process boundaries

Strings are length-aware UTF-8 text (see [language specification](LANGUAGE_SPEC.md)); immutable bytes and mutable bytearray support arbitrary binary values including NUL. Use bytearrays for builders and `joinStrings` for text rather than repeated prefix copying. Native OS string arguments reject embedded NUL. Network and database buffers, file/child handles, synchronization objects and GUI handles have explicit ownership and lifetime rules; GC is not an automatic external-resource finalizer.

- `readFile(path)` and `writeFile(path, text)` handle text; errors throw. `readBytes` / `writeBytes` handle raw bytes. File offset helpers use checked bounds; validate sizes before wrapping arithmetic.
- `args()` excludes argv[0]; zero-based `arg(i)` returns an empty string if out of range.
- `runProcess(program, arguments)` executes an explicit argument vector (not a shell). It inherits standard streams/environment, returns status or 128+signal, and reports exec-not-found as 127 and other exec failure as 126.
- Database file tokens identify a slot and generation; stale tokens fail even if the OS reused its descriptor. Close invalidates the token immediately and defers the descriptor release until pinned operations finish. The opener owns the handle. `dbFileSync` and `dbSyncParent` retry interrupted sync operations; macOS builds can request `TJ_DB_FULLFSYNC=1` with fallback when unavailable.
- Socket/TLS, archive readers/writers and GUI resources have additional limits and caller cleanup in [libraries](LIBRARIES.md).

Open work: complete cross-platform scheduling, collector stress and sanitizer qualification, ownership/foreign-boundary audit and formal synchronization model. Do not equate the lock protocol or GC reachability with application data-race freedom.

The FFI bridge dynamically resolves libffi on first use. Its opaque tokens
hold unmanaged addresses, not GC-managed edges. Explicit owned buffers
must be freed with `ffiFree`; live buffers are pinned through a call.
Synchronous callback reentry resumes the calling mutator and keeps
arguments and errors rooted; foreign-thread and running-fiber callbacks
are rejected. This is not a native-code sandbox. See
[library FFI rules](LIBRARIES.md#native-imports-and-ffi).
