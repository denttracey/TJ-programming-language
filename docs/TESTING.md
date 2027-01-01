# TJ testing and release qualification — R56.1 development preview

Run from a clean source root. Go 1.22+, Python 3, Clang and libffi development headers are required for native qualification; install the appropriate C/desktop development dependencies for optional GUI tests. Use the clang-format 17 or clangd 17 baseline (`CLANG_FORMAT` may name the engine). Do not modify runtime fragments to bypass an unrelated gate. See [compiler setup](COMPILER.md).

## Entry points and scope

```sh
go test ./...
sh selfhost/bootstrap.sh -O3
sh test.sh fast ./tjc ./tjc-stage2-rebuilt
sh test.sh full ./tjc ./tjc-stage2-rebuilt
sh test.sh nightly ./tjc ./tjc-stage2-rebuilt
bash scripts/test/qualify-consolidated.sh nightly
```

| Tier | Scope |
|---|---|
| Go | Frontend/checker, VM, IR model, native runtime integration, environment/documentation registry and source-integrity helpers |
| Bootstrap | Stage 0 builds Stage 1, Stage 1 emits/links Stage 2, Stage 2 emits/links its rebuild; compare IR and binaries and run CLI/execution tests |
| Fast | Generated-file/format and warning gates, Go, numeric keys, ABI, YAML and local HTTP authority/cookies |
| Full | Architecture, native GC, math, web, desktop, BitTorrent, propagation and network suites |
| Nightly | Extended ASan/UBSan/TSan, GC stress, controlled network, structural/native-graph and strict corpus gates, scoreboard |
| Consolidated | Clean-build evidence-producing runner with isolated object cache, per-gate logs, completion marker and source manifest identity |

The standalone legacy VM suite is `sh scripts/test/test.sh`. `tests/` contains executable harnesses and fixture inputs; `tests/qualification/` contains Go package-level checks, and `internal/tj` contains private compiler tests. `bench/` contains performance harnesses. Generated executables, combined selfhost files, reports and verification logs do not ship.

## Current language and strict compiler qualification

```sh
python3 tests/native_strict_coverage.py --corpus-only --expected-count 312
python3 tests/native_strict_coverage.py ./tjc ./tjc-stage2-rebuilt --expected-count 312 --report-json /tmp/tj-strict.json
python3 tests/native_typed_results.py ./tjc ./tjc-stage2-rebuilt
python3 tests/native_generic_results.py ./tjc ./tjc-stage2-rebuilt
python3 tests/native_multiline_literals.py ./tjc ./tjc-stage2-rebuilt
python3 tests/native_range_loops.py ./tjc ./tjc-stage2-rebuilt
python3 tests/native_elif_only.py ./tjc ./tjc-stage2-rebuilt
python3 tests/native_unsigned.py ./tjc ./tjc-stage2-rebuilt
python3 tests/native_signed.py ./tjc ./tjc-stage2-rebuilt
python3 tests/native_crypto_words.py ./tjc ./tjc-stage2-rebuilt
python3 tests/native_temporary_allocations.py ./tjc ./tjc-stage2-rebuilt
python3 tests/native_virtual_dispatch.py ./tjc ./tjc-stage2-rebuilt
python3 tests/native_collection_mutation.py ./tjc ./tjc-stage2-rebuilt
```

The pre-Phase-5 checks cover dispatch through base and interface references,
direct super calls, mismatched overrides, ordered deletion, reference
identity, typed scalar arrays, sorting, and errors in GC-stressed execution.
The map-hash C unit verifies SipHash reference vectors and retained map
capacity/cleared slots; it is part of the parallel sanitizer unit gate.
The new standard sort library increases the strict corpus by one entry.

Strict emission requires retained-path trace evidence (`text_imports=0 legacy_escape=0`), not merely a successful process exit. The standalone corpus is 312 entries per compiler; temporary negative/semantic test fixtures do not change the count. Report native graph/constructor lifetime modes separately when explicitly requested. Use clean `TJ_CACHE_DIR` and explicit optimization profiles; the multi-platform runner retains the exact required profile and evidence gates, including `--native-graph` and `--constructor-lifetimes`. Historical revision-specific runners deliberately retain their older corpus sizes and are not the current source audit.

Go Stage 0 has its own lexer. Selfhost modes exercise:

| Mode | Settings |
|---|---|
| Reference | TJ_COMPILER_ASCII_LEXER=0, TJ_COMPILER_PACKED_LEX=0 |
| ASCII | TJ_COMPILER_ASCII_LEXER=1, TJ_COMPILER_PACKED_LEX=0 |
| Direct packed | TJ_COMPILER_ASCII_LEXER=1, TJ_COMPILER_PACKED_LEX=1, TJ_COMPILER_PACKED_TOKENS=1 |

For a plain eligible source check `TJ_COMPILER_FRONTEND_TRACE=1` includes the direct packed module trace. Feature-bearing sources may require ordinary template processing; setting a flag alone is not proof the direct path ran. Compare emitted IR across modes and run native results under both `TJ_GC_MODE=full` and `generational` (with forced GC via `TJ_GC_STRESS_EVERY=1` where the harness specifies). Range-loop tests also inspect unboxed i64 lowering and runtime allocation counters. Negative fixtures verify diagnostic text, source location where defined, and rejection without crashes or internal-name leaks. The `elif` tests exercise spacing, lazy conditions, ordinary nested else blocks and strings/comments/raw literals. Canonical match tests verify typed scrutinee resolution, exhaustive variant coverage and qualified/unqualified consistency; multiline tests verify delimiter lines and header indentation.

Put source additions in the focused suite and preserve explicit fail-closed counts. Do not use shortened test logs, missing stages, optional fallback or stale outputs as a pass.

## Additional focused qualification

Run `python3 tests/native_allocation_sources.py ./tjc ./tjc-stage2-rebuilt`
for unboxed length/sequence-length emission, zero per-iteration allocation,
empty-array scalar append, scalar bytearray and map lookups (including eager
defaults and checked errors), raw reference indexing, bounded traced reference
arrays, default/disabled loop-root proofs, and shared/immutable copy guards.
The runtime unit covers 32 representation, ownership, collector and execution
configurations; generated code is checked under both collectors and schedulers,
including forced GC.
The consolidated runner requires this gate; it does not replace the parallel
runtime sanitizer gates or benchmark qualification.

The Phase 3 temporary-allocation suite checks raw byte-sequence index reads,
bounded nonescaping scalar-array promotion, checked read/write bounds at
integer extremes, and retained heap storage for returned, called, resized,
and non-entry arrays. It checks the compiler IR and allocation counters
at two loop sizes, direct packed lexer evidence, all five optimization
profiles, both collectors, forced GC, boxed/raw runtime arrays, and shared
bytearray readers in both scheduler modes. The existing array-mutation
suite also checks exact stack bounds/error calls for newly promoted
raw arrays; heap and boxed fallbacks remain strict. The private-object and
private-CFG suites likewise distinguish verified native stack arrays from
managed fallbacks. Phase 3 passes 311/311 strict emissions in each default
compiler, deterministic Stage 2 bootstrap, and the targeted ASan/UBSan
matrix (LeakSanitizer disabled); graph and constructor switches have focused
coverage, not full variant qualification.

The Phase 4A/4B suite checks default direct scalar constructors and setters,
read-only bounded native aggregate-array projection, and fresh scalar-only
structs in extended loop graphs. It verifies constant allocation counts at
100 and 10,100 iterations, direct packed lexer evidence, all five profiles,
both collectors and scheduler/field-storage modes, forced GC, negative and
extreme bounds, catch/finally and loop exits, immutable aliases, replacement
and mutation fallbacks, retained calls, mutable rebindings, globals,
closures and task publication. Across Stage 0 and all three selfhost lexer
paths, 104 semantic configurations passed. The two default 311-entry strict
corpora and byte-identical Stage 2 LLVM IR/binary bootstrap passed; targeted
ASan/UBSan runs (16 executions, LeakSanitizer disabled) and focused graph
and constructor-mode executions passed. No full consolidated nightly,
cross-platform qualification or isolated release timing is asserted.
The historical generated private-object stress script's `array33` typed
lowering failure was reproduced with the unchanged Phase 3 Stage 0
compiler. The private-object ablation benchmark also has a pre-existing
boxed-array IR expectation despite typed scalar-array lowering; the source
was left unchanged. The CFG ablation instead checks the exact current
typed-array and direct-struct constructors and passes.

Phase 4C adds `tests/native_private_replacement.py` (registered in the
architecture gate). It checks exact native stack-field stores and the
managed growable proof at `-O2`/`-O3`, unchanged old element snapshots,
cross-write alias fallback in loops and branches, repeated constructor
owners, field mutation, return/retained-array/retained-element/global/
closure/task publication and mixed-reference records, local catch/finally,
RHS evaluation and extreme bounds. The semantic matrix runs all five
profiles, both collector modes, forced collection, scheduler and
field-storage modes on Stage 0 and the reference, ASCII and direct packed
Stage 2 lexer paths. Allocation counters compare 100 and 10,100 iterations.
The growable proof requires a stable identity-free record graph; the
original churn workload independently checks the 256-element ring across
200,000 iterations. The four compiler/lexer configurations pass 176 semantic executions
(44 each) and the paired allocation-counter checks. Both default strict
corpora pass 311/311; Stage 2 LLVM IR and binary rebuilds match byte for
byte. The focused ASan/UBSan matrix passes 32 executions (LeakSanitizer
disabled), and the graph/constructor-mode fixtures pass 16 executions.
This is not full nightly or isolated release qualification. Historical
parked failures above are not part of this change.

Phase 4D adds `tests/native_temporary_lifetimes.py` to the architecture
and consolidated qualification gates. It verifies fresh cross-block and
dead-arm clears, exact shared typed constructor scratch, unobserved
mixed-field removal, observed-reference and identity fallbacks, and
argument evaluation through catch/finally. Both -O2 and -O3, both collector
modes, field-storage ablations, forced GC, and all three selfhost lexer
paths are covered. Stage 0 and the three Stage 2 lexer configurations
pass 128 runtime executions and 16 paired-size churn runs; targeted
ASan/UBSan passes 32 executions (LeakSanitizer disabled). Go IR tests
also cover live successors, multi-predecessor joins, borrowed roots and
managed field read/write/escape rejection. The unchanged runtime and
original Phase 4C steady-state allocation contract are retained.
See [the scoped allocation evidence](BENCHMARKS.md#r561-phase-4d-temporary-lifetimes-preview-linux-observation).
This is focused Linux preview qualification, not a full nightly, X11,
Darwin or isolated performance result.
An optional historical `native_root_liveness.py` assertion for the
legacy `%tj.gc.dead` IR spelling fails identically with the unchanged
Phase 4C Stage 0 and Phase 4D Stage 0; it was recorded, not weakened.

The allocation-qualification V3 checkpoint resolves the historical
`native_typed_cfg_lifetimes.py` allocation-count failure through compact
precise direct-field storage (45 to 33 managed requests; 48 executions across
both compilers). The array-mutation test now checks the actual typed/boxed
allocation and indexing paths at both -O0 and -O3 (64 executions). The
scalar-constructor test retains exact IR call-count checks and recognizes
the nonallocating null singleton (48 executions). The generational graph
oracle checks both compact and separate array storage (48 configurations),
retaining exact generation and heap accounting assertions.

Run `python3 tests/native_api_contracts.py ./tjc ./tjc-stage2-rebuilt`
for typed integer and file errors, command-line argument preservation,
`with` unwinding, opaque task handles, and cross-task generic mailbox
handoff under both collectors and task scheduler modes.


| Area | Command (compiler pair unless stated) |
|---|---|
| Source check parity | `python3 tests/check_source_tree.py ./tjc ./tjc-stage2-rebuilt` |
| Parser modes | `python3 tests/native_r10_parser.py ./tjc ./tjc-stage2-rebuilt` |
| Selfhost CLI | `sh selfhost/cli_test.sh` (bootstrap runs it); deterministic bounded differential fuzz via selfhost/conformance_fuzz.py |
| Native aggregate ABI | `python3 tests/native_reference_mutable_abi.py ./tjc ./tjc-stage2-rebuilt` |
| Math/ABI | `sh scripts/test/test-math-library.sh ./tjc ./tjc-stage2-rebuilt` (exact rational and Python math oracles, multiple profiles and GC modes) |
| Standard libraries | `python3 tests/native_standard_libraries.py ./tjc ./tjc-stage2-rebuilt` |
| Archive manager | `python3 tests/native_archive_gui.py ./tjc ./tjc-stage2-rebuilt`; `--large` needs at least 5 GiB TMPDIR space |
| Web/TLS | `sh scripts/test/test-web-library.sh ./tjc ./tjc-stage2-rebuilt` (local HTTP/TLS, middleware, cookies, stream and template bounds) |
| GUI | `sh scripts/test/test-native-gui.sh ./tjc ./tjc-stage2-rebuilt`, `python3 tests/native_gui_backends.py` |
| Torrent GUI | `sh scripts/test/test-native-torrent-gui.sh ./tjc ./tjc-stage2-rebuilt` |
| Database | `sh tests/db/run-pager-qualification.sh`, `sh tests/db/run-r49-qualification.sh` and earlier compatibility fixtures |
| Scores | See [benchmarks](BENCHMARKS.md) |

Linux interactive GUI tests require a working X server or Xvfb; Wayland needs a suitable GTK3/wxWidgets environment. macOS AppKit interaction requires a graphical login; compile checks alone are insufficient. For `examples/native_gui_events.tj` click twice and close within the test time limit. Source compatibility checks for optional Windows wxMSW bridge are not Windows qualification. Archive headless actions still check real native build, create/browse and interoperability; they are not GUI interaction tests.

Network integration uses controlled local endpoints, checks errors and protocol results and must not depend on public swarms. Sanitizer and forced-GC paths distinguish full and generational collectors and registered workers. No test runner should silently skip an asserted required prerequisite or loosen a failing assertion.

## R56.1 checkpoint verification and remaining limitation

The R56.1 maintenance checkpoint resolves the five previously parked source/test issues and the subsequently exposed process diagnostic mismatch:

| Resolved issue | Verified correction |
|---|---|
| Packed-storage C unit (`bbda3c1`) | Account for unique, initialized permanent boolean/byte roots, retaining exact heap and scratch-slab assertions; all six configurations pass. |
| Native process diagnostic (`695d265`) | Embedded NUL in executable paths, argv and environment entries is rejected before execution with the standard external-text diagnostic; preserve cleanup and non-NUL validation. |
| `tests/native_language_safety.py` (`46a8efd`) | Complete builtin sample coverage; each compiler passes 249 positive checks, 393 negative cases and 18 native GC/profile executions. |
| Dual-stack DHT fixture (`403df7b`) | Correct the accepted transaction to `TK`, retaining intentional `XX` rejection; both compilers pass, including IPv6 UDP tracker. |
| `tests/interfaces_traits_integration.py` (`39bb7e8`) | Accept the actual diagnostic only for interface construction; both compilers pass all five negative cases. |
| `runtime/source/00_gc_core.inc` (`c9ea0e3`) | Clang-format 17.0.6 whitespace only, with regenerated runtime copies; formatting, Go tests and byte-identical bootstrap pass. |

The documentation follow-up (`2bc5069`) adds fragment validation and corrects library/compiler reference details. The R56.1 pre-promotion gate runs all 310 strict `-O3` emissions against rebuilt Stage 2, with 310/310 passing and retained-path evidence. This is scoped preview evidence, not the complete release policy.

| Remaining parked/environment-blocked issue | Scope |
|---|---|
| Desktop toolchains and platform environments | V3 Linux X11 interaction passed with an authenticated TCP Xvfb test-host adapter; optional wxGTK/Wayland and wxMSW, and native Darwin execution, are not qualified here. |

The allocation-qualification V3 preview passed the scalar-region poll-free
IR and forced-GC overlap probe on Stage 0 and rebuilt Stage 2. Linux default
and enabled X11, archive GUI, GUI ASan/UBSan and torrent GUI suites passed
using a host-only authenticated TCP Xvfb adapter where Unix sockets were
restricted; optional wxGTK/Wayland and wxMSW toolchains were unavailable.
This is concrete Linux GUI evidence, not a native Darwin or Windows pass.
The Phase 0 context ABI extraction fix also cross-compiles the unchanged
context-switch assembly for x86-64 and AArch64 Linux and macOS. Cross-assembly
is not runtime execution on those platforms. Full consolidated Linux and
Darwin qualification and isolated seven-trial performance results remain
open; do not infer a release pass from the focused tests.

## Source integrity and qualified release policy

```sh
python3 scripts/bootstrap/amalgamate-runtime.py --check
python3 scripts/bootstrap/generate-builtins.py --check
python3 scripts/bootstrap/generate-unicode.py --check
python3 scripts/test/check-doc-status.py
python3 scripts/test/check-consolidated-manifest.py
python3 tests/native_r24_release_policy.py
```

The seven Markdown manuals are authoritative; the source manifest covers exact shipped paths/hashes (excluding itself). The doc gate checks R56.1 revision consistency, seven manuals and local links; the knob test checks the exact settings table. Runtime fragments and generated C/Go copies must agree. Full formatting/warning gates remain independent.

Release policy is [machine-readable](releases/RELEASE_POLICY.json): strict count 312, at least seven performance trials and existing regression/platform thresholds. The release verifier requires complete Linux and Darwin nightly evidence, correct graph/constructor-mode reports, checksums, sanitizer gates and qualified compiler/source identities. The consolidated runner archives status, per-gate logs, manifest hash, platform and evidence; a failed or interrupted run cannot record a successful final completion marker. Evidence from another source revision or a fast tier is not a release certificate.

```sh
python3 scripts/release/package-source.py --preview /tmp/tj-source-preview.zip
# Only after both complete platform evidence sets are qualified:
python3 scripts/release/package-source.py --evidence /path/to/linux /path/to/darwin /tmp/tj-source.zip
```

A preview archive is source-only and verifies exact manifest identity and embedded runtime parity; it does not assert the full release policy succeeded. This checkpoint records the verified R56.1 maintenance fixes, the full rebuilt Stage 2 strict-emission gate and documentation/integrity checks; it is not a fully qualified release. Preserve all independent correctness and security gates for future release qualification.

The Phase 5 native boundary gate (`tests/native_phase5.py`) checks trusted
scalar C calls and explicit native imports, GC/scheduler behavior,
checked byte-buffer spans and allocation-request equality across short
and long preallocated append/consume workloads. Collection and dispatch
tests additionally cover ordered deletion, shrinking, stable comparator
sorting, shadowed builtins, and protected overrides.

The automatic-buffer follow-up adds
`python3 tests/native_automatic_buffers.py ./tjc ./tjc-stage2-rebuilt`.
It compares `-O0` and `-O3` output, raw call emission, source-order
evaluation and slice exceptions in every selfhost lexer, both GC modes,
and shared append with fibers on/off. Check zero allocation growth against
the explicit span API, constant/private versus dynamic array index guards,
and NUL/Unicode/empty string and byte values. Existing array mutation,
private object and private CFG fixtures assert exact remaining dynamic and
invalid bounds guards rather than a guard at every proven constant access.
The parallel sanitizer fixture
also checks exact compact allocations and survival after collection.
The R44 C SQLite API fixture repeats bound queries and changes the schema
between executions of an existing prepared statement.

Phase 6 extends the ABI tests with `python3 tests/native_phase6_ffi.py ./tjc ./tjc-stage2-rebuilt`: platform C structs, variadic calls, pointer tokens, synchronous callbacks, failure diagnostics and all 13 public native import boundaries, including the three selfhost lexer paths. The MVT test runs every optimization profile in both GC modes, with fibers on/off; `bench/native_mvt_revision.py` compares identical verified output and independently profiles allocation requests and payload bytes. The rotation-sort variant and buffered default are both included in collection tests.

The standalone allocator ownership linter still identifies the pre-existing
`grown = realloc(tj_db_slots, cap * sizeof(*grown))` in
`runtime/source/30_files_compiler.inc:3112`; this reproduces on the Phase 5
checkpoint and is outside the MVT/FFI scope. Do not treat this as a passing
lint gate. Full cross-platform nightly and isolated performance qualification
remain separate from the development preview.
