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
