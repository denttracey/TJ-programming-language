# Phase 6 R23 — native CFG and dominance (development preview)

R23 builds on R22. Go Stage 0, the VM, the TJ self-hosted compiler, native runtime and independent GC remain in-tree. Language semantics and default optimization switches are unchanged.

## Native primitives

- `compilerPackedCFG(successors, offsets, edges, intervals, work)` builds predecessor CSR, reverse postorder, immediate dominators and dominator-tree entry/exit intervals. Successors are two little-endian uint32 words per block; zero means absent, and block zero is reserved for entry. TJ independently checks terminator kinds and arity. Outputs and seven scratch lanes are preallocated, private, distinct packed bytearrays. The native leaf makes no GC allocations or escaped pointers. Status 0 is success, 1 malformed, 2 unreachable, and 3 ownership/alias/work-budget fallback. Results on nonzero status are discarded, not used as a partially built CFG. The original TJ reference is retained and used on VM and fallback paths. The intersection work budget is eight million steps. The existing packed-buffer limit applies.
- `compilerPackedDefAt(locations, types, intervals, id, block, index)` validates a dense SSA definition and its dominance in one call. Returns zero for absent or nondominating, row+1 for an instruction, UINT32_MAX for a parameter, and -1 for shared mutable storage (checked TJ fallback). The native function does not replace type or root verification. The VM implements the scalar lookup independently.
- Verifier traversal holds packed arena references rather than re-fetching them through each instruction accessor. Both operations have raw i64 return ABI and profiling attribution (`cfg`, `def_at`), so compare common counter categories across R22 and R23.

## Qualification

The nightly adds four ASan/UBSan configurations (both collectors and profiling build modes). The native deterministic test checks 128 generated, renumbered, reachable CFGs, predecessor ordering, 46,930 dominance and definition pairs per configuration using a graph-removal reachability oracle, and malformed/alias/shared fallbacks. A TJ model checks native/reference parity on a diamond, backedge, unreachable branch, duplicate edge and entry-target rejection; the native ABI test checks both raw declarations/calls and internal-only exposure. The new TJ model increases the strict corpus from 278 to 279 source entries. Existing nightly gates are not weakened.

## Remaining work

Complete independent worker heaps, graph-region escape tracking and bulk reclamation, full numeric structural types and metadata, general row cursors, full def-use/liveness, ownership-aware generational write barriers and native LLVM serialization remain outstanding. A native CFG primitive alone does not establish an overall speedup or a full Linux/macOS nightly pass. Human-operated AppKit qualification requires macOS.
