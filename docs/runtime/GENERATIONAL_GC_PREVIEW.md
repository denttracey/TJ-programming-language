# Opt-in non-moving generational GC (Phase 5.9, 5.16, 5.17 and 5.8)

The [GC tuning preview](GC_TUNING_PREVIEW.md) extends this baseline with
compact headers, static fresh/identical-edge proofs, adaptive policy and
major-index optimization. This document describes the original baseline.

`TJ_GC_MODE=full` (default) retains the original full-heap marking and sweeping
algorithm. `TJ_GC_MODE=generational` enables a non-moving nursery/old generation
using the same heap, roots, safepoints, task scheduler, and parallel collector.
No new language/runtime ABI or external runtime is required. The runtime source
and Go-embedded copy must remain identical.

| Environment variable | Default | Effect |
|---|---:|---|
| TJ_GC_MODE | full | full or generational |
| TJ_GC_PROMOTION_AGE | 2 | Number of survived collections before promotion (1–255) |
| TJ_GC_MAJOR_INTERVAL | 8 | Maximum successful minor collections between full collections |
| TJ_GC_NURSERY_BYTES | 2097152 | Additional young payload budget after a collection; minimum 4096 |
| TJ_GC_BARRIER_ELIDE | 1 | Skip remembered-bit writes to young destinations; 0 forces them |
| TJ_GC_WORKERS | auto | Existing collector worker selector |
| TJ_GC_STRESS_EVERY | 0 | Existing forced collection polling interval |
| TJ_RUNTIME_PROFILE | 0 | Generation counts, promotions, remembered scans, sweep work and barrier counters |

## Correctness model

* Mutators stop using the existing world barrier before collection. Pending
  allocation batches are published before tracing; the heap address index is
  immutable during mark. Young marking ignores old destinations. Old objects
  are not reclaimed by a minor collection. A major traces and reclaims both.
* Every newly promoted non-atomic allocation becomes remembered. Unclassified
  non-atomic blocks (including mutable aggregate headers and raw C blocks) are
  always scanned at minor collection, regardless of root reachability. This
  conservative fallback is necessary because not every C store is instrumented.
* Audited backing allocations for array elements, map keys/values and object
  fields carry a tracked bit. Their remembered bit can be cleared only at a
  stopped-world scan proving there are no references to young allocations,
  including interior pointers. All subsequent array index/push, map insert/update
  and object field stores mark the actual destination buffer before writing.
  Replacement buffers start young; aggregate headers remain conservative.
* Promotion occurs during sweep and conservatively remembers promoted pointer
  buffers even when all children will also be promoted. Each heap shard has
  an intrusive nursery list and an intrusive remembered list, separate from its
  primary address-index list. An allocation is in at most one generation list.
  Promotion, cleaning, explicit free and replacement unlink the old membership
  before reusing or freeing storage. The original owner publication protocol and
  persistent address-index tombstone protocol are unchanged.
* The generation-based barrier fast path skips the remembered-bit write when
  the actual destination allocation is young. An already remembered old buffer
  also needs no duplicate list insertion or dirty-bit write. A clean old buffer
  is linked under its heap shard lock before mutation. Constructors initialize
  newly allocated buffers without barriers. This does not skip object locks,
  publication, GC polls, roots, or the actual application pointer store. There
  is no compiler-wide static barrier-elimination pass yet. Private scalar/stack
  optimizations still avoid heap stores entirely.
* Remembered owners join the initial mark queue and are scanned by the same
  persistent parallel workers as reachable young descendants. A per-marker
  probe proves whether an audited old buffer can be cleaned; the owning shard
  sweep worker removes clean candidates only after the mark phase barrier.
  Minor sweep visits only nursery-list objects, while major sweep visits the
  complete heap. Published young payload bytes and object counts are maintained
  on registration, promotion, reclamation and explicit free. The next minor
  allocation threshold is current young live bytes plus the configured nursery
  budget; pending batches and live survivors can exceed the nominal budget.
* The address index still covers the entire heap to preserve interior-pointer
  support, and unclassified old pointer blocks remain conservatively scanned.
  This implementation therefore does not promise sublinear minor pauses.
  Old unreachable remembered owners can retain young garbage until the next
  major; this is intentional and bounded by the configured major interval when
  allocations continue. More precise header barriers, compiler static proofs,
  adaptive age/byte tuning and low-tail-latency optimization remain follow-ups.
  The internal heap header is larger in both modes; language and shadow-frame
  ABIs are unchanged.

## Validation

`sh scripts/test/test-native-generational-gc.sh ./tjc ./tjc-stage2-rebuilt` runs the C graph
oracle and native differential matrix. The oracle checks promotion, cleaning,
old-to-young edges, untracked blocks, resizing, dead nursery reclamation and
major reclamation, list integrity, exact nursery accounting and pre-publication
frees with 1/2/4 survival ages, both barrier settings, both task heap modes and
TLAB settings. The native fixture checks publication, suspended
roots, concurrent mutation of promoted containers and matching checksum in
full and generational modes, with threshold and forced GC. The C benchmark
`python3 bench/native_generational_gc_bench.py` compares five alternating trials
for each worker count with the same allocation requests, checksum and measured
collection schedule. It reports median wall time and collector-only pause
percentiles (not mutator rendezvous time or whole-application tail latency).

Focused sanitizer example:

```sh
TJ_GC_MODE=generational TJ_GC_MAJOR_INTERVAL=4 TJ_GC_WORKERS=4 \
TJ_GC_PARALLEL_MIN_OBJECTS=1 TJ_SANITIZER_STRESS_EVERY=5 \
TJ_SANITIZER_FIXTURES='native_generational_gc_test native_private_cfg_test' \
sh scripts/test/test-native-sanitizers.sh all ./tjc ./tjc-stage2-rebuilt
```

The generational mode remains opt-in pending wider runtime, networking,
self-hosting and macOS validation. Do not interpret the test matrix as a proof
that every native or foreign-library mutation path is safe under a more
aggressive remembered-set policy.
