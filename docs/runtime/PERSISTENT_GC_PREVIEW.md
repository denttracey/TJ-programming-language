# Persistent index and collector-worker preview

This revision builds on the validated parallel-GC preview (TJ 2.9.5-dev). It preserves the independent native, non-moving mark/sweep collector, native LLVM compilation, compiler-generated roots, standalone executables, stop-the-world coordination, and both existing task execution modes. It does not introduce a Go runtime dependency.

## Runtime changes and invariants

- **Persistent heap index.** The sorted pointer vector survives collections. Each indexed allocation records its one-based slot; zero means it is not yet indexed. Explicit free and sweep clear the slot before releasing storage. New allocations are prepended to the relevant heap shard and therefore form an unindexed prefix. Once all mutators are parked, collection compacts the previous vector, sorts only new objects, and merges the two sorted ranges. Surviving objects have their mark bits cleared during sweep. All tracing sees an immutable sorted index. Index compaction and resizing are restricted to stop-the-world phases. Per-shard writes to distinct tombstone slots do not require a new global lock. The existing allocation header is rearranged to store the slot without adding a separate allocation per object. Scratch capacity is reused and shrunk after significant contractions.
- **Interior pointer lookup.** A 1024-entry collector-thread-local page-range cache narrows the sorted-vector search to objects whose start lies in a logical 4 KiB page plus the preceding object. This is a logical lookup unit, not the host OS page size. A generation invalidates cached ranges and object pointers each time the index is prepared. Large objects need no per-page registration. Exact starts, arbitrary interior pointers, and the existing one-past-pointer semantics are preserved. The last object hit can satisfy repeated references without a search. No lookup lock is introduced.
- **Persistent collector pool.** The collecting mutator coordinates and participates in marking and sweeping. Up to 15 additional unmanaged pthread helpers are lazily created once and reused; only the requested subset participates in a phase. An epoch plus mutex/condition-variable completion barrier prevents the phase argument or index from expiring while a helper is using it. A failed pthread creation reduces the actual worker count; explicit tracing shows the actual count. The helpers are joined at normal process exit. This is not full managed-runtime shutdown reclamation, and leak detection is still disabled.
- **Automatic worker selection.** For parallel-managed programs, the default and `TJ_GC_WORKERS=auto` select serial for small heaps or a conservative 2/4/8-worker tier based on heap size, previous survival and available CPUs. The policy reduces the limit when certified scalar regions are active. It is a heuristic, not online performance tuning. A low survival rate can keep moderate heaps serial; very large heaps may still benefit from parallel sweep. Explicit numeric worker requests retain the prior meaning. The legacy serial ABI remains serial.

## Configuration

| Variable | Default | Meaning |
|---|---|---|
| `TJ_GC_WORKERS` | auto | `auto` or explicit 1–16 total collector participants (including coordinator). |
| `TJ_GC_AUTO_MAX_WORKERS` | 8 | Auto-only cap, bounded by available CPU count. |
| `TJ_GC_PARALLEL_MIN_OBJECTS` | 16384 | Eligibility threshold for parallel collection. |
| `TJ_GC_ADAPTIVE` | 0 | Previous optional survival-based collection threshold policy. |
| `TJ_GC_TRACE` | 0 | Print selection changes and actual parallel worker counts. |
| `TJ_RUNTIME_PROFILE` | 0 | Phase timings plus cumulative retained/new index entries, helper creations, phase dispatches. |

`TJ_GC_WORKERS=1` explicitly restores serial GC. It still uses the improved index and lookup. The old full-rebuild collector index and per-phase pthread creation code are replaced, not maintained as alternate implementations. The older cooperative managed ABI and pthread task scheduler are still present, since unification is a distinct change. `TJ_ENABLE_FIBERS=1` remains opt-in. No concurrent/incremental collection is implemented.

## Validation and benchmark

Bootstrap both compilers with `sh selfhost/bootstrap.sh`. Run `sh scripts/test/test-native-parallel-gc.sh`, `sh scripts/test/test-native-gc-scaling.sh`, `sh scripts/test/test-native-runtime-scaling.sh`, and the normal native runtime and networking regressions. The collector test now includes indexed explicit-free tombstones, cross-page interiors, one-past pointers, index compaction, repeated reclamation, pool reuse, and automatic worker tiers. The language matrix now includes auto-selection with TLAB on/off. `scripts/test/test-native-gc-scaling.sh` adds auto to the existing 1/2/4/8 matrix and prints reuse statistics. If a backed-up previous source directory exists, bootstrap it and run `sh scripts/test/test-native-gc-compare.sh /path/to/previous/tj-src` (or append `tjc` for Stage 0) to alternate matched trials across both revisions. The comparison refuses to compare different graph fixtures. Both harnesses accept `TJ_GC_BENCH_TRIALS`, `TJ_GC_BENCH_WORKERS`, and `TJ_GC_BENCH_MUTATORS`.

Focused sanitizer testing:

```
TJ_GC_WORKERS=4 TJ_GC_PARALLEL_MIN_OBJECTS=4096 \
TJ_SANITIZER_STRESS_EVERY=1000 TJ_SANITIZER_FIXTURES=native_gc_parallel_test \
sh scripts/test/test-native-sanitizers.sh all
```

This revision passed the Go tests, separated Linux bootstrap steps (exact Stage 2 binary comparison plus smoke fixtures and CLI/conformance), collector matrix (11 C cases + 16 language cases), six ASan/UBSan and six TSan graph cases, 30 application scaling runs, and 15 Stage 2 collector scaling runs. Focused 1024-task, cancellation, polling, roots, bytearray, cross-target assembly and async HTTP tests passed. See `verification/gc-index-*` logs. The monolithic bootstrap and full lightweight runs encountered the container's per-call limit; bootstrap was completed as separate commands, and interrupted lightweight sections were tested individually. Full networking, full original sanitizer matrix, and native macOS revalidation remain outstanding. Earlier logs in verification are historical.

Three-trial, interleaved Stage 0 fixed-work comparisons against the previous source on Linux showed lower median indexing time (about 63–65%) across 1/2/4/8 workers, with 365 collections in all measured trials. The Stage 2 scaling benchmark selected two GC workers in auto mode for the main graph workload; four was faster on this machine. The short-lived allocation fixture did not show consistent improvement: very low object survival limits the value of persistence and the added index-slot bookkeeping has a cost. Benchmark results depend on available CPU and machine load; rerun on an otherwise idle Mac. Automatic selection is not guaranteed to be optimal. There is no claim of a universal speedup. See `verification/gc-index-compare-12.log`, `gc-index-compare-48.log`, `gc-index-scaling-stage2.log` and `gc-index-short-lived.log`.
