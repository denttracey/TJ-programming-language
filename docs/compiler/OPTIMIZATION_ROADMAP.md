# Remaining optimization and release roadmap

The Phase 4 Extended CFG revision passed full Linux and macOS bootstraps.
Phase 5.1–5.7 introduces private allocation placement and scalar replacement.
Phase 5.11–5.15 adds traced frame fields, multi-block private structs/arrays,
conditional materialization and last-use caller root clearing within the
[checked scope](../../CHANGELOG.md#compiler-history-phase5-traced-cfg-preview). The following items are explicit carryovers,
not silently dropped or marked complete.
The [generational GC preview](../runtime/GENERATIONAL_GC_PREVIEW.md) adds opt-in minor/major collection and conservative remembered barriers.

| Milestone | Remaining work | Acceptance evidence |
|---|---|---|
| 5.11–5.15 follow-up | General GC-traced stack `V` layouts and managed arrays, multi-block classes/maps and virtual alias joins, multi-region allocation sinking/materialization, interprocedural safepoint summaries and root-slot compaction | Escaping/publication/identity negatives, recursive aliases, GC traces of live children, verifier negatives, sanitizers and differential tests |
| 5.8 follow-up | Static fresh-map construction and identical private field-edge proofs implemented; general cross-block alias/safepoint proofs and broader audited store coverage remain | Demonstrate ownership/generation proof; retention and concurrency stress; barrier-on/off parity |
| 5.9 follow-up | Opt-in nonmoving generational collection, nursery accounting and bounded adaptive policy implemented; whole-heap index tuning remains | Correct remembered sets, promotion, full/minor collection, root scanning, scheduler safepoints and shutdown; independent TJ runtime |
| 5.10 | Expanded GC throughput, latency, RSS, allocation and native-task benchmarks implemented; platform and real workload comparisons remain | Equivalent workloads; allocation counts/bytes, GC time and pause percentiles, RSS and thread/task scaling |
| 5.16 follow-up | Per-shard intrusive remembered/nursery lists and survival-age promotion implemented; finer header barriers and policy tuning remain | Old-to-young edge coverage, safe promotion, retention and mutation tests |
| 5.17 follow-up | Parallel remembered scanning, shard-local cleaning and young-only minor sweep implemented; broader task/network validation and latency tuning remain | Scheduler and mutator synchronization, parallel marking, safe publication, cancellation/shutdown tests |
| 5.18 | GC auditing and cross-platform verification | Full Linux/macOS self-rebuild, sanitizer, stress and graph-oracle tests for full/minor modes |
| 5.19 | Compact 64-byte header implemented in Phase 6.14 on tested 64-bit Linux ABI; macOS verification pending | Header alignment, atomic state, TLAB and sanitizer checks |
| 5.20 | Bounded survival/retention-driven adaptive nursery and promotion policy implemented, opt-in; R15 adds configurable cap and telemetry | Permanent old identity, survival bounds, pressure major, mutation stress, short-lived and retained workloads |
| 5.21 | Minor/major-specific worker histories and conservative serial threshold implemented | Independent tuning tests, fixed worker parity and measured workloads |
| 5.22 | Exact major index hint refresh implemented, selectable; further latency tuning remains | Index integrity and equivalent-work major latency comparison |
| 5.23 | Default-mode qualification script implemented; full remains default pending cross-platform and performance review | Both full and generational bootstraps, complete audit and acceptable RSS/latency across workloads |
| 6.1 | Private reduced-ABI scalar clones implemented; general dead-argument and public ABI transformations not attempted | Remove proven constant parameters in private clones, keep public original ABI and call signatures, deterministic dedup and code-size caps |
| 6.2 | Bounded recursive/effect-preserving scalar call and division/remainder CFG expansion implemented; managed-frame and cyclic callees remain follow-ups | Bounded recursion handling, preserve execution order, traps, observable effects, cancellation and GC safepoints; reject unsafe cases rather than unrestricted inlining |
| 6.3 | Exact acyclic integer/boolean edge facts and bounded signed comparison implications implemented; general loop/range/algebraic analysis remains | Dominating edge facts, joins and loop invalidation, overflow/NaN and short-circuit correctness, differential tests |
| 6.4 | Dense verifier tables, production use-count omission, unchanged-block reuse, ASCII lexer and conservative template preflight; full self-compile throughput remains to qualify | Isolated, alternating same-machine trials, stage-by-stage timings, deterministic IR, executable size, real workload and compile-memory comparisons |
| 6.5 | Safe literal-divisor native lowering implemented; broader native scalar performance tuning remains | Controlled regression measurements and code-generation comparisons |
| 6.6 | Compact strings/field metadata, empty-array allocation elision and batched serial sweep implemented; shared-reader object locks, verified field hints and compact 64-byte header implemented; broader synchronization and latency tuning remain | Equivalent work, latency, memory and task scaling measurements |
| 6.7 | Comprehensive networking and concurrency regression | Full runtime, cancellation, networking and stress matrices |
| 6.9 | Bounded managed array promotion in non-entry blocks and continuation-free object materialization; unrestricted elimination remains | Broader scalar replacement and escaping fallback tests |
| 6.10 | Bounded arrays and private managed fields in traced shadow slots; arbitrary layouts and interior references remain | GC and lifetime verification, native task/sanitizer tests |
| 6.11 | Bounded 96-root CFG interference coloring and dead parameter/result handoff with explicit clears and conservative fallback; unrestricted coloring and callee-specific safepoint analysis remain | Forced collection, reuse/retention counterexamples, CFG and verifier checks |
| 6.12 | Multiple terminal and continuation-free nonterminal regions materialize separately; arbitrary identity flow remains | Identity, alias, publication and branch/loop differential tests |
| 6.13 | Identical private-edge proofs across fixed-array and object CFG stores; general alias and generation proofs remain | Sound cross-block ownership, alias and generation analysis |
| 6.14 | 64-byte header, batched root scans; opt-in sharded serial-frontend major sweep; workload-sized auto sweep implemented; latency qualification remains | Isolated equivalent-work runtime profiling and memory tests |
| 6.15 | Final collector default selection | Adaptive generational GC intended default only after representative performance and memory qualification; full GC retained as reference |
| 6.16 | Packed AST columns/edges, numeric aggregate type metadata, IR type tags, inline immutable operand/predecessor vectors and dense packed emission columns; complex type adapters and managed instruction records remain | Allocation/RSS and semantic parity, deterministic IR |
| 6.17 | Scoped planning/candidate/rendering regions, earlier scanner and candidate release, reused planning scratch and bounded slab allocation; whole-phase lifetime partitioning remains | Peak RSS, live graph/roots and full compiler bootstrap |
| 6.18 | Parallel planning/rendering, opt-in cost-balanced task lanes and clone proposals, acquisition/contended counters; scaling remains under qualification | Stable IR and bounded-memory admission at varying worker counts |
| 6.19 | Alternating common-input benchmarks, explicit worker configuration, JSON raw trials and separate memory profiles implemented | Equivalent work, phase times, peak RSS, allocation counts, code size and independent checksums across sizes and platforms |
| 6.20 | Measured per-wave dispatch shrink and bounded recovery within admission ceiling; hard RSS enforcement remains | Worker fallback, collector parity, actual mutator overlap, peak RSS and multicore trials |
| 6.8 | Release validation | Full Linux/macOS self-rebuild, cross-platform regression/sanitizer/stress, runtime/network/task checks, reproducible packages and standalone binaries |

See [Phase 6 parallel/resource preview](../../CHANGELOG.md#compiler-history-phase6-parallel-preview) for the current worker policy, runtime controls and validation commands.

A proof must precede any aggressive optimization: neither retained ABI nor
conservative fallback is a correctness defect. No roadmap item requires a Go
runtime dependency for TJ applications. The compiler, native C runtime,
independent GC, lightweight tasks and native networking remain TJ-owned.

See [Phase 6 compiler epochs preview](../../CHANGELOG.md#compiler-history-phase6-compiler-epochs-preview) for the new compiler-only flags and qualification commands.

See [Phase 6 packed compiler preview](../../CHANGELOG.md#compiler-history-phase6-packed-compiler-preview): fixed-width numeric AST columns, checker/binding/definition type IDs, scoped root release, read-only AST publication and capped split compiler scratch arenas are implemented. Packed variable-length edges, full numeric semantic/IR types and earlier reclamation of still-referenced graphs remain follow-ups.

See [Phase 6 IR pipeline preview](../../CHANGELOG.md#compiler-history-phase6-ir-pipeline-preview): packed AST edge vectors, numeric expression checking and IR opcodes, packed verifier columns, opt-in renderer scratch regions, earlier job graph release, batched LLVM text assembly and wave/worker profiling are implemented. Complete semantic/IR numeric migration, fully packed instruction storage, lifetime-proven reclamation of all function-local graphs and lock-level contention profiling remain open.

### Phase 6 writer-gate and language preview

See [PHASE6_WRITER_LANGUAGE_PREVIEW.md](../../CHANGELOG.md#compiler-history-phase6-writer-language-preview) for the compiler-private capability gate, named AST kinds, numeric map reads, guarded scalar text operations, batch private vector updates, packed IR rendering snapshots and finer deterministic job lanes. This revision also introduces bounded source sugar (interpolation, scalar-literal defaults, noncapturing local helpers) and typed torrent API wrappers. The full numeric semantic/optimizer migration and intra-function parallelism remain open. Experimental writer, columnar and fine-lane modes remain opt-in.

### Language correctness checkpoint (Phase 6 remains open)

Optimization resumes on the desktop closeout baseline with explicit carryovers. See [A–K closeout and Phase 6 restart](../../CHANGELOG.md#compiler-history-ak-phase6-restart). See [language spec](../LANGUAGE_SPEC.md) and [follow-ups](LANGUAGE_SEMANTICS_FOLLOWUPS.md). This does not mark any unfinished Phase 6 optimization complete.

## Language-safety checkpoint

Phase 6 remains open. See [language safety preview](../../CHANGELOG.md#compiler-history-phase6-language-safety-preview) for strict optimized indexing, exception propagation, length-aware text and generated builtin signatures. Run the scoped correctness regressions before accepting each performance change.

See [Phase 6 compact frontend and root handoff](../../CHANGELOG.md#compiler-history-phase6-compact-handoff-preview) for the combined 6.4/6.16/6.17/6.11/6.19 increment and its remaining limits.


## Phase 6 lowering preview

- `TJ_COMPILER_PARALLEL_LOWER=0` disables candidate-worker lowering while leaving the existing render path. `TJ_COMPILER_BALANCED_IR=0` selects the contiguous render lanes. These are optimization ablations, not compatibility backend selectors.
- Fresh candidate workers only read the frozen registry. The coordinator joins all submitted tasks before publishing candidate results and before specialization mutates the registry. Output remains source ordered. Weighted batches adapt to remaining AST work, with a bounded number of nodes per lane and a serial tail.
- `TJ_COMPILER_WORKERS=4 TJ_COMPILER_MEMORY_BUDGET_MB=2048` requests four workers subject to admission. The trace `lowering wave lanes=` reports submitted lanes, not simultaneous CPU execution. Keep the existing memory guard and benchmark before increasing the normal budget.
- `TJ_COMPILER_EDGE_COMPACT=1` (default) uses a dense packed remap; `0` retains the uncompressed ablation. `tests/native_phase6_lowering_bench.py` checks equal output hashes across serial, compact-edge, reference-parallel and adaptive-parallel modes, and measures wall time/peak RSS separately from trace emissions.
- `tests/native_phase6_same_input.py` now fails on output hash mismatches. Performance acceptance requires same compiler generation/link profile and identical source inputs. Further tuning remains open; no speed claim follows from an architectural change alone.

### Phase 6 scheduler stability checkpoint

Compiler leaf-task pools no longer use the elastic application pool growth rule. Their actual pthread count is capped at the initially admitted width; application pools remain elastic. Dynamic admission adjusts dispatch width, not existing OS thread count. Candidate waves are bounded, use weighted packed metadata, skip small tails, and release merged results. The cap is an admission invariant, not a hard process RSS limit. `tests/native_compiler_worker_cap_unit.c` submits 32 leaf tasks to a two-worker pool. `tests/native_auto_worker_regression.py` verifies self-host IR hashes, exit codes, admitted counts, and pool widths. Parallel speedup is not a qualification claim; measure matched workloads with tracing disabled.

### Phase 6 private fused lowering and YAML graph checkpoint

- Fixed-arity SSA emission writes small operand spans directly to graph slabs. The compiler-only dense integer cache is lazily rooted in serial mode and fully initialized before parallel publication; application integer allocation semantics are unchanged. AST traversal caches immutable edge metadata and small candidate waves avoid temporary name maps.
- `TJ_COMPILER_FUSED_LOWER=1` (when candidate workers are enabled) lowers fresh extended functions and verifies/optimizes/renders them on the owning worker. The worker publishes a retained plan, not its intermediate managed SSA graph. Scalar specialization remains an ordered coordinator operation. `TJ_COMPILER_FUSED_LOWER=0` provides an unfused retained-path ablation; `TJ_COMPILER_WORKERS=1` remains the conservative default. Effect-reporting mode retains the graph for the audit instead of fusing it.
- `tests/native_fused_lowering.py` requires actual fused functions, worker admission and identical serial/unfused/fused output for a mixed scalar/managed fixture. `tests/native_compiler_parallel_sanitize.sh` includes the mixed fixture under both collectors and schedulers. `tests/native_phase6_fusion_bench.py` records serial, unfused and fused medians with tracing excluded from timed runs. A passed determinism test is not a claim of speedup; inspect `faster_than_serial` and `faster_than_unfused` separately.
- YAML now composes tagged graphs and provides separate safe construction, explicit lossy JSON projection and graph emission. See the [YAML guide](../guides/YAML_TJ.md) for APIs, safety boundaries, pinned event/graph tests and the independent emitter audit.

### Phase 6 compiler pthread stack correction

The macOS graph-parallel qualification exposed a SIGBUS in native pthread
self-host lowering (fibers disabled). The original Linux compiler also faults
when the default secondary pthread stack is reduced to 512 KiB. Compiler
non-fiber leaf pools now request a minimum 4 MiB stack, preserving larger
platform defaults and the platform guard. Ordinary application pools, GC
worker stacks, task semantics, and the admission cap are unchanged.

The worker-cap unit checks the actual stack size on Linux and Darwin.
`tests/native_auto_worker_regression.py --constrain-pthread-stack` injects a
512 KiB default stack for new pthreads on Linux without changing the main
thread stack; Darwin uses its native defaults. It checks strict self-host
emissions against the serial SHA-256, both GC policies, auto/fixed dispatch,
and both scheduler modes. Run the complete qualification again on macOS;
Linux fault injection does not certify macOS or the AppKit manual tests.

Performance follow-up: profile strict self-host compilation by phase before
changing defaults. Prioritize dense unboxed SSA storage and avoiding repeated
per-function allocation/root registration, then reusable worker scratch and
larger weighted waves only when memory and determinism gates permit. Preserve
serial defaults for small jobs; measure identical IR, elapsed time and RSS
against the frozen Phase B seed and Go Stage 0. No throughput claim follows
from the stack correction alone.
