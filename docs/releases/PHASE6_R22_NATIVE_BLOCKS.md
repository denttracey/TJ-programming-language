# Phase 6 R22 — native block primitives (development preview)

R22 builds on R21. It does not change the language, default GC mode, or the
experimental graph-transfer default. Go Stage 0, the independent VM, native C
runtime and GC, and self-hosted TJ compiler remain in-tree.

## Implemented

* `compilerPackedRemap(dst, src, map, start, count)` appends a complete SSA
  operand span using dense IDs encoded as `id+1` (zero means missing). All
  inputs are checked before the destination length changes. A private mutable
  destination and private or immutable mapping are required during concurrent
  execution; shared sources use the ordinary read guard. Aliasing source and
  destination is supported. Aliasing destination and map is rejected. The
  invalid/fallback sentinel is `4294967295`. Existing checked TJ traversal
  remains the fallback for shared ownership and missing IDs. Scalar call
  expansion and CFG inlining consume this primitive.
* `compilerPackedIndexBlock(rows, handles, locations, block)` builds dense
  definition locations in one native traversal. Each definition occupies two
  words (`block+2`, `position+1`), zero means undefined; parameters have block
  code 1. Status 0 is success, 1 is invalid/duplicate (the caller discards the
  incomplete index), and 2 is a nonprivate or aliased destination (no writes;
  checked TJ fallback). The verifier continues independent type, dominance,
  store initialization, exception, root and synchronization checks. It uses
  a combined location column instead of two managed bytearrays. The ordinary
  per-buffer 64 MiB limit still applies; the dense combined table supports at
  most 8,388,608 locations.
* Both builtins are compiler-internal, have unboxed native result and scalar
  parameters, generated signature records, and independent VM implementations.
* Operation telemetry includes `take`, `span_get`, `validate_rows`, `remap`
  and `index_block`. Totals that include new categories must not be compared
  directly to R21's old-category totals; compare common categories and global
  lock counts separately. Packed instrumentation can still be compiled out.
* Transfer ablation holds fused lowering and persistent-arena settings equal
  across both arms. The only candidate-specific override is transfer itself.

## Qualification

The consolidated nightly includes four ASan/UBSan configurations (both
collectors, both profiling build modes), a deterministic 128-span oracle
(24,512 words per run), 512 definition locations, alias/invalid/duplicate
cases, native raw ABI emission and external rejection, and executions with
both collectors at stress levels 0 and 1. Existing strict matrices, bootstrap,
GC and GUI qualification remain mandatory. Preview packaging is not a claim
that all gates have passed.

## Remaining architecture

No independent complete worker GC heap, full-region graph reclamation, complete
native CFG/dominator/def-use implementation, complete structural type identity,
fully numeric signature catalog, compiler-wide unboxing, or new generational GC
barrier protocol is claimed. The new operations are private numeric primitives,
not a replacement for TJ's language semantics or independent verifier. LLVM
serialization remains structured TJ code. Optimized performance is a measured
acceptance criterion, not guaranteed by this change. Interactive AppKit requires
macOS and a human-operated graphical session.
