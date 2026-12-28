# Native lightweight task and parallel heap revision

This source revision extends TJ's native runtime without linking the Go
runtime into TJ-generated applications. Go is still needed to build the
Stage 0 compiler. The self-hosted Stage 1/2 compilers and compiled programs
use TJ's own C runtime and independent, non-moving mark/sweep GC. System
libraries such as libc, pthreads and the dynamically loaded TLS/GUI libraries
remain platform dependencies when used.

## Build and run

```sh
cd ~/Desktop/tj-src
sh selfhost/bootstrap.sh
sh scripts/test/test-native-lightweight.sh
sh scripts/test/test-native-runtime-scaling.sh
sh scripts/test/test-native-context-abi.sh
sh scripts/test/test-native-runtime-optimization.sh
sh scripts/test/test-native-managed-parallel.sh
sh scripts/test/test-native-parallel.sh
sh scripts/test/test-native-gc.sh
sh scripts/test/test-native-bytearray.sh
sh scripts/test/test-language-runtime.sh
sh scripts/test/test-network-regression.sh
sh scripts/test/test-hybrid-network.sh
```

Lightweight tasks are explicitly enabled at process launch, not compiler
build time. They are opt-in pending native macOS/ARM64 runtime validation:

```sh
./tjc-stage2-rebuilt build examples/native_lightweight_tasks_test.tj -o tj-lightweight
TJ_ENABLE_FIBERS=1 TJ_POOL_INITIAL_WORKERS=1 TJ_REQUIRE_GC=1 ./tj-lightweight
```

`TJ_ENABLE_FIBERS=0` (or unset) selects the existing elastic pthread pool.
`TJ_POOL_INITIAL_WORKERS` selects the fixed native worker count in fiber mode;
legacy pthread mode may grow past its initial size. The main TJ thread is not
counted as a pool worker. The task scheduler can steal not-yet-started tasks;
already-started stackful tasks stay pinned to their native worker to preserve
TLS/foreign-library assumptions. `TJ_FIBER_STACK_BYTES` selects the guarded
stack size, default 512 KiB, with a valid range of 64 KiB to 16 MiB. Fiber mode
supports up to 4096 live task handles; join completed tasks to reuse slots.
Stackful tasks yield cooperatively at taskYield, synchronization waits and
supported poll waits. There is no time-sliced preemption of arbitrary code.

Native context switching supports the ordinary SysV x86-64 and AAPCS64 ABIs.
ARM64e pointer-authenticated and CET-enabled configurations are explicitly
excluded; requesting fiber mode in an unsupported build fails rather than
silently selecting a different scheduler. Cross-compiling the switch assembly
is useful but does not validate full runtime execution on another platform.

## Cancellation

`taskCancel(handle) -> bool` requests sticky cooperative cancellation and
returns false for an unknown, joined or already finished task. A valid queued
task still starts and can observe cancellation. `taskCancelled() -> bool`
returns the cancellation state of the current task (false on the main thread).
CPU-bound code should check it at an explicit checkpoint and yield if other
lightweight tasks need the worker. No task stack is forcibly unwound from
another thread. A canceled task can finish cleanup and return its normal int
result, which join returns normally, or throw an error which join propagates.

Blocked channel send/receive, mutex acquisition, join, and positive-timeout
single/multi-descriptor TCP poll can wake on cancellation. A wait that cannot
complete throws `task cancelled`; an operation already ready/completed may
succeed instead (no rollback of completed I/O or delivered messages). Canceled
joins release the claim on the child; canceled sends release undelivered
rendezvous state. If a task exits while holding a mutex, the mutex is poisoned
as in the earlier runtime. Close/drain/destroy channels and join all tasks
explicitly. Existing network-job/HTTP cancellation APIs remain distinct from
task cancellation; taskCancel does not abort arbitrary libcurl or foreign calls.

## Parallel heap and GC

- Small-object TLABs remain native allocations with reference-counted slabs.
- Allocations enter bounded per-mutator/thread registration batches. Publish
  batches on threshold, at GC handoff, before parking, and on task/thread exit.
  Atomic registration state coordinates early free and publication; the owning
  shard serializes published-list mutation. Accounting is updated per batch.
- The stop-the-world collector only traces after all other mutators publish and
  park. Compiler shadow frames, task arguments/results/errors, channel slots,
  suspended task shadow frames, and registered async-network roots are traced.
  Large heap indices use radix sorting; sweep statistics and slab release
  counts are aggregated rather than updated for each reclaimed allocation.
- Mutable objects have task ownership IDs. A private object can use the
  lock-elided single-object path. Publication at spawn, channel send and
  writes to shared arrays/maps/structs traverses reachable mutable children,
  handles cycles, and permanently changes them to shared ownership before
  the reference is exposed. Shared values use exact object locks; shared
  buffer pairs acquire locks in address order and collapse aliases.
- The distributed reader gate still excludes legacy multi-object writer
  operations; there is no blanket claim of unrestricted lock-free heap
  mutation. Multi-step read/modify/write operations require explicit language
  synchronization even when individual accesses are safe.
- `TJ_DISABLE_OWNERSHIP=1` and `TJ_DISABLE_TLAB=1` are diagnostic fallback
  switches. `TJ_RUNTIME_PROFILE=1` emits accumulated call counts and wait
  times; these are not exclusive wall-clock durations.

## Blocking-I/O and locking audit

| Area | Current synchronization / limitation |
| --- | --- |
| Heap registration, realloc/free | Shard lock plus atomic registration and slab reference counts; no GC while a mutator is executing a C helper. |
| Array, map, struct, bytearray operations | Private ownership fast path; shared exact locks and distributed reader gate; ordered pair locks for buffer copies. |
| Generic object conversion, traversal, printing, legacy runtime calls | Global writer gate retained for consistency with shared object helpers. |
| Channels, mutexes, task joins | Wait releases the writer gate and parks the GC mutator; fiber mode suspends the task stack and resumes it after notification. |
| Atomic add | Returns the result of its own atomic fetch-add, not a separate later load. |
| `tcpPollReadable` | GC-aware park; positive waits can suspend fiber and observe cancellation. |
| `tcpPollMany` | Copy descriptors/interests into native stack storage while guarded; release writer gate during a positive wait; fiber scheduler polls the pinned stack records; reacquire gate before allocating managed result. Cancellation and actual readable/writable socket events have dedicated fixtures. |
| Nonblocking TCP send/receive helpers | Use nonblocking syscalls; existing writer protection for managed buffer access remains. |
| DNS, synchronous connect, blocking TCP send/recv, direct UDP exchange | Synchronous legacy helpers can block a worker and hold the writer gate. Prefer nonblocking peer transport and async network jobs where possible. Full offload needs unmanaged snapshots and explicit I/O lifetime/cancellation policy. |
| Async tracker/HTTP jobs | Foreign native workers use registered roots and immutable inputs or atomic reply buffers; publish results under the network lock. Job cancel is distinct from task cancel. |
| HTTP batch singleton, synchronous libcurl calls | Legacy singleton and disk-commit paths remain serialized. |
| File I/O, process launch/wait, stdin/stdout, desktop GUI | Legacy synchronous/foreign paths remain guarded; they are not general fiber-aware asynchronous I/O. GUI remains subject to platform thread affinity. |

Do not remove these remaining global guards solely to improve benchmarks:
shared mutable graph traversal, foreign libraries and blocking operations
need individual ownership/lifetime and synchronization contracts. The audit
is a concurrency review, not a proof of absence of races across every API.

## Strict scaling benchmark

`scripts/test/test-native-runtime-scaling.sh` processes the exact same 20,000 global input
indices, 32 logical chunks, and 32 spawned tasks at every pool size. It
verifies the reference checksum 200238890 and checks the trace-reported
worker count at 1, 2, 4, 8 and 16 workers. Serial and parallel paths run the
same logical task bodies. The timed parallel path includes creating tasks
and joining them. `TJ_SCALING_MODE=pthread` is an optional comparison of
initial (elastic) pool sizes, not a fixed-worker scaling test.

```sh
./tjc-stage2-rebuilt build bench/native_managed_parallel.tj -o tj-managed-bench
TJ_ENABLE_FIBERS=1 TJ_POOL_INITIAL_WORKERS=4 TJ_RUNTIME_PROFILE=1 ./tj-managed-bench 20000 32
TJ_DISABLE_OWNERSHIP=1 TJ_ENABLE_FIBERS=1 TJ_POOL_INITIAL_WORKERS=4 TJ_RUNTIME_PROFILE=1 ./tj-managed-bench 20000 32
```

Run timing measurements on an otherwise idle system; the supplied Linux
verification environment has a 4-CPU quota and concurrent verification jobs.
The profiler includes overhead and can accumulate overlapping waits. Correct
checksums, fixed worker counts and reduced lock operations do not themselves
establish multicore speedup.

## Sanitizers and platform tests

```sh
sh scripts/test/test-native-sanitizers.sh asan
sh scripts/test/test-native-sanitizers.sh tsan
```

The harness explicitly marks emitted LLVM definitions for ASan/TSan,
compiles the native C runtime with sanitizers, and runs both native scheduler
paths under forced GC (including no-TLAB checks for individual allocation
bounds). UBSan checks the instrumented C runtime; it does not add source-level
undefined-behavior checks to hand-generated LLVM IR. LeakSanitizer is disabled
because the process-lifetime runtime and detached worker pool do not perform
full shutdown reclamation. TSan startup address-layout collisions are
retried; actual race reports fail the test. The harness does not suppress
races or fall back to pthread mode when testing fibers. The stack-switch
bridges call the compiler-rt fiber hooks; only the small switching routines
are excluded from ordinary instrumentation.

`scripts/test/test-native-lightweight.sh` checks nested joins, synchronization, published
objects, real socket readiness, cancellation, and 1024 suspended task stacks
with one worker under forced GC. `scripts/test/test-native-context-abi.sh` compiles the
actual switch assembly to Linux and Darwin x86-64/ARM64 object files. Native
ARM64 and macOS execution must still be run on suitable hardware. See
`verification/RELEASE_VALIDATION.md` for the actual run status in this archive.
