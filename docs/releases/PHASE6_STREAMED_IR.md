# Phase 6 streamed IR and packed root scratch preview

Baseline: `tj-src-phase6-ssa-storage-preview.zip`, focused macOS qualification from `tj-phase6-ssa-storage-Darwin-20261129-172339.tar.gz`.

## Implemented

- Native Stage 2 `emit-ir`, `build` and `run` use a per-function line buffer and an atomic rename from a securely created sibling temporary file. The writer is compiler-internal, restricted to the coordinator, and does not publish the destination before successful completion. Files created via the stream use mkstemp permissions (0600). Normal error exits clean temporary files; SIGKILL or a host crash may leave an orphan temporary file. The buffered reference is `TJ_COMPILER_STREAM_IR=0`.
- Allocation counters report cumulative managed heap requests, requested payload bytes, and live payload bytes at phase boundaries. They are opt-in (`TJ_COMPILER_ALLOC_TRACE=1`); these counters are not libc malloc counts or peak process RSS. Profiling adds accounting overhead, so use ordinary timing runs for benchmarks. Parallel snapshots are taken after worker joins and publication, not while workers are mutating the graphs.
- Root analysis queues, visited marks and last-use indices use packed uint32 storage. Last-use values include the block stamp (1024 stride under the existing 768-ID function cap), avoiding resetting the entire vector on each block. Independent verification remains enabled. Clear/reuse is confined to scratch that cannot escape to retained records.
- Fixed-width IR formatter includes indentation in its single output allocation, and stable weighted lane sorting caches the current weight and previous index.
- Both compilers retain strict native source checking; compilerIRStream is a gated internal ABI. The new declaration is included in strict output only for modules that actually call it. No Go runtime is added to native applications. New streaming operation is for the native self-hosted CLI, not the legacy VM.

## Scope not completed

The mutable SIRInstruction structure still contains individually managed records. Existing optional packed immutable emission columns remain available, but this revision is **not** a full mutable instruction arena or end-to-end unboxed SSA representation. Reusable scratch buffers are not a general-purpose bulk-reclaiming arena for escaping graphs. The root changes improve local analysis overhead, not complete interprocedural root elimination. Scheduling avoids repeated reads but does not establish a general parallel performance advantage. Full release and macOS qualification remain outstanding.

## Qualification and benchmarks

Use `scripts/test/test-phase6-streamed-ir.sh /absolute/path/to/ssa-storage-report.tar.gz /absolute/path/to/ssa-storage-source.zip`. It bootstraps, tests both compilers, compares deterministic native IR, checks transactional streaming and both collectors, and benchmarks identical frozen source input with the previous binary. The older compiler cannot compile the new source because it does not know the new internal streaming builtin; using the exact older compiler source is required for fair comparisons. Output archives are focused-only, not release certificates.
