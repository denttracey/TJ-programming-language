# GC tuning and default-mode qualification preview (Phase 5)

This revision extends the nonmoving generational collector; the default
remains `TJ_GC_MODE=full`. The Go-embedded runtime is byte-identical to the
standalone C runtime. Generated applications still use the native TJ runtime
and do not link the Go runtime. The public object and shadow-frame ABI are
unchanged. A new internal constructor symbol requires the matching runtime.

## Static write-barrier proofs (5.8)

* Verified structured `map.new` lowers to `tj_map_fixed_fresh`. All keys and
  values were evaluated before construction, no reference to the new map
  can escape before return, and its helper has no GC poll. Its backing buffers
  are freshly allocated even on resize. `TJ_GC_BARRIER_ELIDE=0` selects the
  normal barrier path in the new helper. Non-structured code retains the old
  constructor. Arrays/struct constructors already initialize fresh storage.
* Structured lowering keeps one fresh object candidate within each block.
  An identical `field.write` of the exact original SSA reference is removed
  only for a fresh struct whose address has not been exposed. Root registration
  and safepoints do not expose its address; promotion does not change the edge.
  The original post-store GC poll is retained. Any other use (including passing
  the object to a call, storing its address, nonidentical field mutation, or
  crossing a block boundary) abandons the proof. This is not a global alias or
  general young-generation proof; normal old-to-young mutations still use the
  barrier. The reference compiler profile does not perform this structured
  lowering. No static store-elision option is needed at runtime.
* Audited tracked destinations remain array elements, map keys/values and
  object fields. All mutable paths (`tj_setindex`, `tj_setfield`, `tj_push`,
  `map_put_mode`) run the barrier unless within a fresh constructor. New backing
  allocations are tracked; unclassified pointer blocks remain conservative.
  No changes to ownership publication, object locks, task roots or GC polls.

## Compact metadata (5.19)

Reorder the header and use independent atomic bytes for the 0/1 mark and
remembered flags and 0/1/2 registration state. The object lock and owner ID
remain independently atomic. `size_t` index slots retain their previous width;
all five list/slab pointers remain full width. Payload alignment still follows
`max_align_t`. The Linux LP64 header is 80 bytes instead of 96. The former
64-byte layout has not been restored; further compression requires a different
representation and remains a Phase 6 investigation.

## Adaptive policy (5.20–5.21)

| Option | Default | Meaning |
|---|---|---|
| `TJ_GC_NURSERY_ADAPTIVE` | `0` | Enable bounded survival/rate-based nursery changes and old-growth major triggers |
| `TJ_GC_NURSERY_BYTES` | `2097152` | Initial budget; adaptive range is initial/4 (at least 4096) to 8x initial, saturating on overflow |
| `TJ_GC_PROMOTION_AGE` | `2` | Fixed age 1–255 if explicitly set; otherwise adaptive ages 1–4 when adaptive policy is on |
| `TJ_GC_MAJOR_INTERVAL` | `8` | Maximum consecutive minors; old growth can force an earlier major |
| `TJ_GC_WORKERS` | `auto` | Separate minor/major measured worker histories; explicit worker requests retained |
| `TJ_GC_MAJOR_INDEX_EXACT` | `1` | Refresh exact index hints in high-survival generational major collections; 0 disables the new refresh |

The policy runs only in the stopped world, estimates young allocation rate
using monotonic time, and bounds growth/shrinkage steps. Low survival with a
slow producer shrinks the budget; high survival or high allocation rate grows
it. Forced collection stress disables the adaptive budget update, so stress
coverage is not suppressed. Old age is represented by a permanent sentinel,
not a comparison against a changing promotion threshold. Promotion still
remembers pointer-bearing blocks and preserves all existing old-to-young
edges. Early majors are based on old growth since the previous major and
preserve the fixed maximum minor interval.

Worker auto-selection uses the actual young+remembered workload for minors,
whole-heap workload for majors, and separate survival and timing buckets.
Small workloads stay serial; larger ones sample nearby worker counts. Explicit
worker counts are still subject to the existing minimum-object threshold and
available parallel runtime. Index history remains independent of worker
history. Exact major hints prevent expensive binary search for stale slots
when old allocations are reclaimed; a linear refresh may be less profitable
when almost everything survives. The index remains nonmoving and covers the
entire heap, including interior pointers.

## Validation and performance (5.10, 5.18, 5.23)

Run the quick gate:

```sh
sh scripts/test/test-native-gc-qualification.sh ./tjc ./tjc-stage2-rebuilt
```

The architecture test includes the new static proof and policy matrices. The
new C oracles test permanent promotion identity under policy changes, bounded
budget decisions, pressure majors, independent worker tuning, exact index
slots and complete reclamation. The task matrix checks full/generational parity,
static proof negatives, adaptive threshold and fixed age operation, TLAB and
fiber/pthread paths. The reference collector graph tests remain available.

Run the expanded benchmark separately from other CPU-intensive jobs:

```sh
python3 bench/native_gc_tuning_bench.py ./tjc ./tjc-stage2-rebuilt
```

It warms up, alternates five trials, checks independently derived checksums and
identical allocation counts/payload bytes, measures 120 explicit collections
on retained/mixed/transient heaps with one, four and auto workers, and reports
throughput, RSS, p50/p95/p99/max pauses and separate major/minor samples. Explicit
collector timing excludes waiting for mutators. Native task comparison uses
8 suspended graphs with 1/4 task workers, actual runtime allocation counts,
GC totals, aggregate rendezvous wait, and process peak RSS. The application
uses natural collection triggers, so collection counts may differ. No speedup
is asserted; larger nursery budgets can increase peak RSS. Performance changes
must be evaluated against both collectors and a range of real workloads.

For broader qualification on each platform, run:

```sh
sh scripts/test/test-native-gc-qualification.sh --full
```

This executes both bootstrap modes, architecture regressions, selected runtime
and networking suites, sanitizers, reference graph tests and benchmarks.
`TJ_GC_QUALIFY_ALL_NETWORK=1` additionally runs the complete networking suite.
The script does not automatically change the collector default. A production
switch requires review of Linux/macOS reproducibility, sanitizer and scheduler
results, retained/transient/mixed heap behavior, peak RSS and real application
latency. Current measurements show workload-dependent tradeoffs; full GC remains
reference and default. Further major pause, compact metadata, compiler-wide
static proofs, general traced stack layouts and Phase 6 carryovers remain on
[the roadmap](../compiler/OPTIMIZATION_ROADMAP.md).
