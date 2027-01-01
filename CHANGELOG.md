# Phase 6 R56.1 verification and diagnostic maintenance preview

- `2bc5069`: validate documentation fragments (including historical anchors), repair links and restore library/compiler reference details.
- `bbda3c1`: account for permanent boolean and byte roots in the packed-storage test without changing GC behavior.
- `695d265`: use the standard embedded-NUL diagnostic for native process executable paths, argv and environment entries, retaining pre-exec rejection and cleanup.
- `46a8efd`: restore complete language-safety builtin sample coverage; both compilers pass 249 valid signatures, 393 negative cases and 18 native GC/profile executions each.
- `403df7b`: fix the dual-stack DHT test's accepted transaction; both compilers also pass IPv6 UDP tracking, with intentional mismatch rejection retained.
- `39bb7e8`: accept the actual selfhost interface-construction diagnostic only for that negative case.
- `c9ea0e3`: correct one clang-format whitespace difference and regenerate runtime copies; formatting, Go tests and byte-for-byte Stage 2 IR/binary bootstrap pass.

The promotion gate passed 310/310 strict `-O3` emissions on rebuilt Stage 2. All five previously parked source/test issues and the exposed process diagnostic mismatch are resolved. Headless X11 remains deferred. The [benchmark evidence](docs/BENCHMARKS.md) retains the historical R56 shared-host measurements; no new R56.1 performance qualification or full cross-platform release is claimed.

## Phase 5 automatic optimizations (on top of Phase 6)

- Fuse checked immutable slice append and slice decoding in both native
  compilers without changing source spelling, evaluation order or bounds
  diagnostics. Fuse three simple typed immutable string/bytes operands.
- Elide guards for verified in-range constant indexing into fixed private
  stack arrays; retain checks for dynamic and out-of-range indices.
- Decode unescaped JSON strings directly from source spans and copy escaped
  string runs in bulk. Keep Phase 6 MVT span views and caches.
- Reuse bounded lexical SQL metadata across repeated bridge statements;
  rebind parameters, resolve current schemas and execute each time. Add
  parsed-session/pager read APIs alongside the existing parsed-write API.
- Keep automatic loop builders, general loop range proofs, schema-dependent
  plan caching and typed lazy SQLite rows as subsequent optimization work.

## Phase 6 MVT, native-service and general C ABI preview

- Default to stable buffered merge sort, O(n log n) time and O(n) reusable
  scratch. Preserve the explicit stable no-auxiliary-array rotation API.
- Extend the trusted C ABI through libffi: natural-layout nested structs,
  promoted variadics, opaque pointers, bounded owned buffers and synchronous
  callbacks. Require direct native imports for all public service modules;
  core and compiler-internal rules remain separate.
- Render MVT templates with numeric instructions, immutable shared JSON
  spans, lazy cached scopes and direct scalar output spans. Preserve
  escaping, limits and Phase 4/5 runtime optimizations.

## Phase 5 binary buffers and native boundary preview

- Preserve Phase 4 allocation and lifetime proofs. Coallocate ordinary
  binary payloads and small buffers; append checked source spans without
  intermediate byte objects or integer boxes in strict native lowering.
- Require explicit imports for SQLite, archives, BitTorrent, GUI and a
  trusted scalar C ABI. Retain general service builtins and the separate
  frozen VM; arbitrary C ABI types and callbacks remain future work.
- Make ordered map deletion expected amortized constant-time with sparse
  capacity reclamation. Add stable in-place comparator sorting, user
  function precedence for collection builtin names, array removal
  methods and checked protected-to-protected virtual overrides.

## API contract preview

- Add scoped `with` cleanup, opaque `Task` handles, and a typed bounded mailbox for native workers.
- Use checked exceptions for binary and archive writes and give integer failures typed error codes. Deprecate `toInt` in favor of `parseInt`.
- Document `args()` and migrate the Archive and Torrent examples to preserve empty arguments. Add Unicode-scalar `string.slice(start, count)`.

## Allocation-sources preview

- Return strict native length and sequence-length results directly as i64 in both compilers, eliminating temporary integer boxes while preserving checked sequence errors and shared read guards.
- Move boxed length allocation outside the object read guard. Avoid a temporary scalar box when an empty boxed array can transition to unboxed storage on its first typed append.
- Add focused allocation-count, representation, GC and scheduler regressions and a required qualification gate. Keep the collection policy, publication barriers and ordinary integer/byte-cache contract unchanged. See the scoped Linux counter comparison in [benchmarks](docs/BENCHMARKS.md#r561-api-contracts-allocation-sources-preview-linux-observation); this is not isolated release performance evidence.

## Allocation-lifetimes preview

- Strict typed buffer operations use native integer lengths, byte values and offsets; integer-key membership and integer-valued map defaults/results use non-retaining scalar calls. Dynamic and retaining boundaries still use managed values.
- Default raw reference indices eliminate temporary index boxes; small ordinary reference arrays coallocate their traced slots. Verified bounded private arrays with constant in-range accesses can become independent traced root slots even in extended typed graphs.
- Fresh loop-local roots can die after the last proven use; other loop-local and cross-block proofs remain separately controlled. Immutable byte sources no longer take copy locks; the mutable destination and both mutable operands retain their existing guards.
- See [focused verification](docs/TESTING.md#additional-focused-qualification). This is a development preview, not isolated benchmark or release qualification evidence.

## Phase 3 temporary-allocation preview

- Both compilers use checked unboxed indices for typed byte-sequence reads and promote eligible nonescaping scalar arrays in bounded extended and raw graphs. Escaping and unproven cases retain their managed representation.
- Pass both default 311-entry strict corpora, byte-identical Stage 2 bootstrap, and focused semantic and sanitizer coverage. See [shared-host observations](docs/BENCHMARKS.md#r561-phase-3-temporary-allocation-preview-linux-observation); no full release qualification is asserted.

## Phase 4A/4B aggregate-temporary preview

- Make checked typed scalar struct constructors and field writes the strict default, retaining explicit boxed-mode diagnostics and independently testable late fusion. Managed identities and reference fields retain their existing representation.
- Extend verified private-field promotion to nonescaping scalar-only structs in extended graphs and project small read-only arrays of fresh scalar records into checked native stack fields. Mutating, replacing, escaping and publishing remain managed; 4C and 4D are not included.
- Both default 311-entry strict corpora, deterministic Stage 2 bootstrap, targeted sanitizers and the new 104-configuration semantic suite pass. See [shared-host churn observations](docs/BENCHMARKS.md#r561-phase-4a4b-aggregate-temporary-preview-linux-observation); this is not a release qualification.

## Pre-Phase-5 correctness and native-module registration preview

- Dispatch public instance overrides through class and interface references; preserve direct super calls, constructors and nonoverridden direct calls. Reject incompatible overrides.
- Add ordered map deletion, typed array pop/remove and the in-place standard sort module; remove session index tombstones and use the shared sort in Redis. Key string and byte hashing per process with SipHash-2-4. Root map key snapshots across concurrent deletion.
- Divide native signature ownership into subsystem manifests and generate the shared compiler-internal access policy. This does not yet remove global native entry points, provide a general FFI or retire qualified diagnostic backends. Phase 4 optimizer passes remain intact.

## Phase 4D temporary lifetime preview

- Shorten proven fresh roots across blocks by default and on private dead branch arms; preserve existing root and physical-slot verification, explicit ablation switches and conservative escapes.
- Scalar-replace nonescaping typed mixed records whose managed fields are unobserved in extended graphs; reuse a per-invocation stack constructor pack without changing runtime behavior.
- Add focused GC, allocation, error, alias and scratch-layout tests. This is a development preview, not isolated release qualification.

## Phase 4C private typed array replacement preview

- Extend checked native stack-field projection to fresh scalar-only replacements, preserving the old element's scalar snapshot. For private growable arrays, reuse initial distinct records only when reverse CFG path checks rule out uses of old references after any replacement.
- Enable the narrowly bounded growable proof at `-O2` as well as `-O3`; leave general private-object policy unchanged. Escaped identities, repeated owners, alias mutation and explicit local exception successors retain original managed operations. No runtime/collector/locking changes.
- Add direct IR checks, allocation counters, all profiles and both GC/field-storage/task modes, plus negative alias and exception paths. The original churn ring no longer allocates during eligible steady-state replacement. See [Phase 4C churn evidence](docs/BENCHMARKS.md#r561-phase-4c-private-replacement-preview-linux-observation). Phase 4D remains separate; no full release qualification is asserted.

# Phase 6 R56 compiler and native aggregate ABI preview

## R56 surface cleanup and documentation checkpoint

- Both compilers resolve unqualified exhaustive enum match arms using the statically known nominal scrutinee, including canonical generic arguments; dynamic any subjects retain the explicit/unique enum rules.
- Multiline brace literals ignore internal indentation/newlines but require commas and report unclosed braces at the opener.
- Half-open integer range loops evaluate start and end once left-to-right, use an immutable body-local index and unboxed counter without range-induced heap allocation, and handle normal/continue/cleanup exits without wraparound. Six representative loops migrated in lexer, binary and math.
- Both parsers now reject the duplicate chained-conditional spelling in favor of elif; 286 canonical branch headers migrated, with no pass logic changes. Stage 0 and rebuilt Stage 2 passed 310/310 strict emissions, byte-identical Stage 2 bootstrap, and match/multiline/range/elif regression tests.
- Consolidate 118 prose notes into seven manuals plus the source manifest and release policy. Preserve original measurements in [benchmarks](docs/BENCHMARKS.md); current preview limitations and parked issues in [testing](docs/TESTING.md). Full release qualification is not claimed.

Both parsers now handle `Option` and `Result` directly. Common self-hosted
AST productions write child IDs into the arena, and IR verification and root
preparation reuse read-only metadata within block scans. Private native
calls can copy back mutated fields and return a fresh scalar or
reference-bearing aggregate in the same call. Caller-owned managed output roots precede copy-back application; eligibility is opt-in and restricted to proven straight-line private calls. The older scalar-region test was reported failing on R55.2 and R56 because it expected a poll-free scalar loop. Current compiler details and measured R56 baselines are preserved in the [compiler](docs/COMPILER.md) and [benchmark](docs/BENCHMARKS.md) manuals.

# Phase 6 R55.2 archive performance preview

Batches TAR output and buffers header reads. Archive codecs use bounded runtime
operations for byte checksums, match ranges and alphabet shifts. Short Huffman
codes decode through a prefix table. Compressed TAR browsing reports its unpacking
phase and removes the spool file on cancellation.

# Phase 6 R55.1 archive browser preview

Archive list clicks preserve the selected row. The browser can filter the entire
archive by filename or path and retains marked entries across pages and filters.
The macOS backend enables the standard title-bar minimize button for TJ windows.

# Phase 6 R55 streaming archive preview

Adds bounded archive I/O, ZIP64, progress and cancellation, archive browsing and
selective extraction, native file drops, portable path collision checks, and
reproducible creation. Reduces allocation churn and moves nullable types into
both parsers. Linux qualification included a 2,147,483,679-byte stored ZIP round trip and ZIP64 offsets above 4 GiB; file APIs raised the stream ceiling to 1 TiB while in-memory limits stayed bounded. Live file-drop coverage was X11, not AppKit/Windows.

# Phase 6 R54.2 archive safety preview

Integrates decoder tree validation and rejects implicit parent case collisions. R55 streaming and GUI expansion remain pending.

# Phase 6 R54.1 archive folder selection preview

Adds folder selection, recursive archive creation, empty directory preservation, and directory roundtrip tests for all five formats.

# Phase 6 R54 archive manager preview

Adds a native archive manager example with multi-file selection, named
ZIP and TAR creation, gzip/bzip2/XZ tarballs, and extraction into a new
folder.

# Phase 6 R53 regex and AES hardening preview

Adds positive and negative lookahead and fixed-width lookbehind.
Replaces secret-indexed lookup tables in AES and AES-GCM with
fixed-work arithmetic.

# Phase 6 R52 native standard libraries preview

Adds Unicode-scalar regex matching, native ZIP and TAR archives, DEFLATE,
gzip, bzip2, XZ/LZMA2, MD5, SHA-256, and AES. The codecs and cryptography
are written in TJ. Independent interoperability checks exercise both
compilers.

# Phase 6 R51 source cleanup preview

The desktop stack uses the platform-native toolkit and shared app packager.
Compiler and runtime sources include clearer build and GUI boundaries,
and portable Go tests now have their own qualification directory. Benchmark
commands live alongside their workloads in `bench/`.

# Phase 6 R50 web, native GUI and runtime preview

Compiles MVT templates at registration, adds layout sections, scoped partials and conditional alternatives, and reports allowed methods on HTTP 405. Extends the native GUI with editable multiline text, replaceable lists and vertical resize anchors. Reuses scalar boxes and appends HTML-escaped values directly to output buffers.

# Phase 6 R49.1 SQLite maintenance preview

Clears runtime warnings in GCC and Clang, checks release documentation and runtime formatting, and runs the database-handle lifetime tests as part of consolidated qualification.

# Phase 6 R49 SQLite compatibility preview

Adds online backup restart and destination locking, custom C VFS rollback I/O, FTS5 proximity and column filters with BM25, writable trigram FTS5 tables, chained joins, UTF-16 binding and callback results, and expanded C statement and busy-handler APIs.

# Phase 6 R48 SQLite compatibility preview

Adds Unicode61 and ASCII FTS5 tokenization, weighted BM25, incremental FTS5, R-Tree and secondary index updates, page-preserving in-memory backups, and expanded SQL and C APIs.

# Phase 6 R47 SQLite compatibility preview

Adds writable FTS5 and R-Tree storage, file-backed physical backups, grouped and outer-join SQL, schema PRAGMAs, and C aggregate and window callbacks.

# Phase 6 R46 SQLite compatibility preview

Adds all WAL page sizes, UTF-16 database encoding, WITHOUT ROWID tables, attached databases and super-journal recovery, JSONB, read-only FTS5 and R-Tree access, expanded C APIs, and database handle hardening.

# Phase 6 R45 SQLite compatibility preview

Adds rollback page sizes from 512 through 65,536 bytes, WAL and read-only C connections, prepared SELECT metadata, named and numbered bindings, numeric RANGE frames, window chaining, CAST, and JSON table scans.

# Phase 6 R44 SQLite compatibility preview

Adds DELETE-mode journal writes and recovery, dbstat and generate_series, expanded window SQL, derived tables, and a static sqlite3 C API subset.

# Phase 6 R43 SQLite SQL preview

Adds typed expressions, persistent triggers, and window functions.

# Phase 6 R42 SQLite and YAML preview

Adds foreign keys, persisted views, CTEs and a YAML-only configuration API.

# Phase 6 R41 SQLite compatibility preview

Expands native TJ SQL with constraints, numeric types, compound queries, index statements and WAL savepoints.

# Phase 6 R40 SQL and WAL preview

Adds indexed WAL reads, sparse shared commit plans and sustained stress benchmarks.

# Phase 6 R39 shared WAL preview

Adds TJ-owned WAL initialization, multi-segment indexes and online truncation.

# Phase 6 R38 shared WAL preview

Adds opt-in shared WAL writes, checkpointing and cross-process qualification.

# Phase 6 R37 database preview

Adds bounded structural edits, shared WAL read snapshots, relational SQL and Redis expiry persistence.

# Phase 6 R36 database preview

Adds direct SQLite leaf updates, detached snapshots, SQL and Redis extensions, and database benchmarks.

# Phase 6 R35 SQLite pager and WAL preview

Adds bounded multi-page B-trees, indexes, WAL recovery and exclusive locking.

## Phase 6 R34 — SQLite and Redis preview

- Add pure TJ database modules, interoperability tests and examples.

## Phase 6 R33 — index, boxing and root preview

- Add native graph snapshot validation, checked scalar byte-array calls and conservative widened-root elision.

## Phase 6 R32 — integer forwarding and index preview

- Add conservative integer box forwarding and root slot removal.
- Reuse checked native graph indexes and Go root-use indexes.

## Phase 6 R31 — native call planning preview

- Reuse native aggregate mutation and output layouts across calls in both compilers.
- Reduce mutation-analysis scratch and signature interning work.

## Phase 6 R30 — CFG reuse and rooted native reference returns (development preview)

- Reuse immutable predecessor and dominance columns after exact topology validation, and allocate root traversal scratch on demand.
- Add caller-rooted reference returns for native aggregate calls in both compilers, including CFGs and mutable parameters.
- Add a comparison runner for previously completed nightlies.

## Phase 6 R29 — packed renderer (development preview)

- Use the numeric target tape for retained instruction positions and counts.
- Count roots during verification and reuse that count when preparing emission.
- Run the retained target verifier against the actual compiler model.

## Phase 6 R28.1 — nightly formatting hotfix

- Keep the fiber platform condition stable under the formatter so the nightly can verify the preprocessed runtime without shifts in allocation profiling line numbers.

## Phase 6 R28 — compiler and test infrastructure (development preview)

- Keep C graph and workspace checks active with `-DNDEBUG`.
- Register Go environment settings under typed keys and check their documentation.
- Reuse packed numeric type codes in the self-hosted verifier and emit LLVM string escapes from bytes.

## Phase 6 R27 — native desktop bridge and compiler hot path

- Allocation-free ASCII integer-literal validation in selfhost sirValidInt; no new comparative benchmark claim.
- GTK3/wxWidgets Wayland bridge on Linux and compile-checked Windows wxMSW source; full Windows compiler/runtime and desktop qualification remained open. X11 and AppKit retained.

## Phase 6 R26 — graph workspace and cache development preview

- Bounded per-worker and nested-call scratch lanes, retaining at most 1 MiB per lane; verified graph-directory reuse between preparation/root layout, with independent dominance/root checks and bulk temporary reclamation.
- Trusted native caches with corruption-as-miss, safe eviction and linker-asset ownership rules; platform-format verification checks token equality/idempotence and restores canonical source bytes before timed evidence.
- R26's historical graph corpus was 279. Complete cross-platform performance/release qualification remained required; no new GC barrier elision or compiler/runtime retirement.

## Phase 6 R25 — integrated native graph analysis (development preview)

- Borrow existing numeric graph slabs through a bounded native block directory; build definition/use indexes, conservative root-clear proofs and safepoint-cycle checks with bulk-reclaimed numeric scratch regions. Direct root interference avoids managed event buffers. Experimental `TJ_COMPILER_R25_GRAPH=1` retains independent TJ fallback and verification.
- Enforce trusted installation ownership and non-writable asset components in both compilers. Preserve R24 transactional output and cache integrity.
- Normalize macOS release evidence, recompute benchmark source hashes from archived files, bind recorded timed build inputs to qualified IR and shipped runtime/linker, and add native graph, frontend fuzzing and model gates.
- Full independent worker heaps, persistent native function graph, complete structural type migration, native serialization and optimized cross-platform release qualification remain outstanding.

## Phase 6 R24 — graph analysis, artifact integrity and release gates (development preview)

- Add opt-in whole-function native GC-root interference analysis using bounded private scratch storage and a reference fallback. Preserve independent physical root verification and keep the new path disabled pending performance qualification.
- Publish complete native executable and IR artifacts transactionally; reject symlink and nonregular output destinations and preserve hardlink referents and previous outputs on failures.
- Use versioned content-verified native object caches across both driver paths; validate index and object ownership, permissions, kind and digest before reuse.
- Require complete Linux/Darwin security, correctness, deterministic bootstrap and controlled performance evidence before non-preview packaging; preserve explicit development preview mode. Add fail-closed negative tests and exact source manifest checks.

## Phase 6 R23.1 — compiler security and memory-safety hardening (development preview)

- Fix the unrooted worker-count use-after-free in the parallel GC white-box test using the supplied scalar-copy patch.
- Extend the supplied Go linker-script patch to the TJ self-hosted compiler: remove implicit project-local runtime and linker lookup, resolve executable paths through OS APIs, require canonical regular installation assets, restrict toolchain environments, and reject relative toolchain locations.
- Add private Stage 2 build/run workspaces with normal-exit cleanup and preserve existing project intermediate filenames; clean Stage 0 run workspaces on fatal exits.
- Add mandatory cross-compiler installation-security and parallel-runtime sanitizer gates. Preserve R23 optimization policy, all existing gates, Go Stage 0, VM and independent native runtime/GC.

<a id="phase6-r21-zero-copy"></a>
## Phase 6 R21 zero-copy packed transfer and native verification (development preview)

- Add compiler-internal `compilerPackedTake`: detach external atomic backing storage into a GC-traced immutable bytes owner without copying. Inline payloads and empty builders use the existing safe snapshot path. Source aliases observe an empty mutable builder; published mutable sources are rejected. The VM preserves destructive-freeze semantics through its independent string representation. Terminal token, signature and renderer columns use this operation; explicit ownership-ablation mode keeps snapshot fallback in rendering.
- Experimental `TJ_COMPILER_R21_TRANSFER_RENDER=1` consumes the row and operand slabs of unpublished nonpersistent fresh-worker graphs after verification, preserving signature parameter IDs independently. Shared/persistent arenas and deferred scalar graphs are not consumed. Default remains off pending optimized performance and memory qualification. Existing retirement still resets old graph epochs and releases unneeded mutable backing storage. This is not an independent worker GC heap or immediate reclamation of all graph allocations.
- Replace the structured verifier's repeated row and operand bounds checks with `compilerPackedValidateRows`, a native block traversal with an unboxed result and checked operand length. Semantic dominance, types, exception edges, GC roots, safepoints and synchronization verification remain unchanged. Native `compilerPackedSpanGet` consolidates checked numeric signature parameter lookup; returns invalid-ID sentinel for malformed/out-of-range spans. Both compilers and VM recognize the new operations only for compiler-internal source. Private numeric reads skip the generic paired guard when ownership is proven and tracing is disabled.
- Keep R20.1 clock validation and separate packed-profiler builds. Benchmark option `--candidate-transfer-render` isolates experimental ownership transfer. The new native operations are not individually attributed in the older packed-operation histogram; compare aggregate runtime reader/object lock counters as well. No optimized speed/memory target is asserted.
- New native sanitizer, VM, compiler-internal rejection, cross-compiler execution and worker transfer parity gates. Retain strict corpus 278, Go Stage 0, VM, independent native C runtime/GC, structured finalizers and standalone applications. Complete structural type identity, unboxing, independent worker heaps and GC barrier architecture remain outstanding. Full Linux/macOS nightly and interactive AppKit are distinct qualification requirements.

## Phase 6 R20.1 qualification-shell hotfix (development preview)

- Avoid empty-array expansion under `set -u` in the R20 immutable sanitizer build loop, fixing the macOS Bash compatibility failure after the independent timing gate. Both profiling modes and both GC modes remain required. Compiler and runtime sources are unchanged; optimized nightly and performance qualification remain pending.

<a id="phase6-r20-immutable-access"></a>
## Phase 6 R20 immutable access and profiling isolation (development preview)

- Retain numeric instruction type codes in the columnar renderer and hoist reference renderer row/operand storage out of traversal loops. Experimental `TJ_COMPILER_R20_FROZEN_RENDER=1` takes immutable numeric snapshots after graph verification; the default avoids copying. Immutable native reads retain bounds checks and do not borrow unmanaged pointers. Full independent worker graph heaps and removal of per-field ABI calls are not implemented.
- `TJ_NATIVE_PACKED_PROFILE=0` excludes the packed-operation instrumentation at compile time. Both native linking paths distinguish their runtime object caches; default remains profile-capable. This does not compile out all runtime telemetry. The separate `--profile-compilers` benchmark option lets timed binaries omit packed profiling without losing instrumented measurements. Recovery of the R19 optimized serial regression is unverified.
- Reuse one publication traversal workspace across shared array extension, preserving transitive ownership clearing, alias identity and existing remembered-set barriers. Not a new GC or bulk graph allocator.
- Cross-check monotonic, suspend-inclusive and external process clocks, retain anomalous timed trials separately, retry only timing anomalies and require deterministic IR across successful emissions. Darwin clock support is untested on macOS. Profile phase timing validity is separate from correctness and allocation telemetry.
- Focused Linux: Go tests; stage-0/1/2 IR reproduction (-O0 bootstrap links); frozen and columnar renderer comparisons; full selfhost frozen-render parity; ASan/UBSan with full/generational GC and packed profiler enabled/disabled; profiling isolation smoke; 278-source corpus preflight. Full optimized comparison, nightly and interactive AppKit remain outstanding. Preserve Go Stage 0, VM, independent C runtime/GC and no Tor integration.

<a id="phase6-r19-packed-span"></a>
## Phase 6 R19 packed spans and operation-level profiling (development preview)

- Append initialized numeric operand spans with one checked native operation (`compilerPackedFill`), including raw unboxed count, value and offset; reject invalid reservations before extending the visible span. Preserve boxed VM compatibility and restrict the operation to compiler-internal mode. Private packed access skips redundant synchronization helper entry when tracing is disabled. Shared mutation still uses the existing guard; immutable snapshots remain independent.
- Use bulk numeric copying for instruction rows and bulk initialization for verifier and optimization scratch columns. Hoist worker job/merge metadata and final renderer index columns out of loops. Reuse earlier resolved structural type entries during source-ID cache construction; spelling bridges remain.
- Route typed monotonic clock calls through a scalar native ABI. Record packed-operation calls and acquired shared reader/object locks in runtime profiles, and flag impossible phase durations in benchmark JSON without discarding the measured wall clock. The cause of the R18 anomalous timing has not been conclusively established.
- Focused Linux checks: Go tests, stage-0/1/2 builds, identical self-hosted IR (bootstrap binaries linked at -O0), packed fill bounds, internal-only access, immutable snapshots, GC stress and sanitizer tests, control-flow and persistent worker parity. Full optimized bootstrap and nightly qualification remain required; preliminary operation profiles are diagnostic, not a controlled revision-speed comparison.
- This preview does not implement a separate worker heap, complete bulk graph reclamation, fully packed metadata/IR throughout both compilers, full integer unboxing, full structural type identity, new module-wide publication protocol or a redesigned parallel GC barrier. Preserve the R18 production structured finalizers, independent C runtime/GC, VM and Go Stage 0.

<a id="phase6-r18-ownership"></a>
## Phase 6 R18 ownership and frozen metadata (development preview)

- Freeze the permanent signature/name/schema catalog before worker admission; keep mutable clone registration in a separate tail and preserve all original numeric signature IDs. Add shallow record sealing with independent child ownership. Deep graph sealing still traverses shallow-sealed records. Native and VM both reject mutations of sealed record fields.
- Preserve the serial compiler's private ownership across worker admission when parallel work is requested. Task publication and writes into shared containers still clear ownership transitively. Audited immutable packed and buffer reads bypass object locks; mutable accesses retain ownership/locking checks. `TJ_COMPILER_R18_EARLY_OWNERSHIP=0` and `TJ_COMPILER_R18_FROZEN_METADATA=0` support diagnosis; do not use those ablations as substitutes for default qualification.
- Retire backing storage of finished nonpersistent worker instruction arenas; retain frozen published graphs. This is partial arena reclamation, not a separate GC heap. Full packed representation, compiler-wide unboxing and complete structural type identity remain unfinished.
- Move historical Go textual GC root and parallel lock finalizers into test-only differential oracles. Production native compilation requires retained typed IR; the VM and Go Stage 0 remain. A symbol audit prevents the old finalizers from entering the production compiler. This does not remove every historical emitter helper from the source tree.
- Add ownership and shallow seal ASan/UBSan checks, frozen registry/clone regression and production symbol audit. Benchmark harness accepts an explicit common source tree, driver generation and structured runtime lock telemetry. Strict corpus remains 278 entries. Optimized stage-2 IR reproduction and focused tests passed; full Linux/macOS nightly, optimized binary parity, interactive GUI and measured performance targets are separate qualification requirements.

<a id="phase6-r17-packed-inline-retire"></a>
## Phase 6 R17 packed CFG inlining and buffer retirement (development preview)

- Replace CFG inliner and linear CFG flattening SSA string-keyed remapping and temporary operand/predecessor arrays with direct packed numeric spans and maps. Reuse unchanged rows where valid; verify rewritten graphs before acceptance.
- Use packed physical root-site records and reusable traversal/epoch scratch for structured root-layout verification. Go retained target verification rejects unbalanced, nested, empty or multi-call writer guard regions, guarded GC polls and calls into user functions. This verifies structured records before rendering; it does not remove the historical reference backend's textual GC and locking passes.
- Cache resolved backend type spellings by source structural type ID after nominal schema registration. Remaining spelling-based interfaces, boxed metadata and Go managed instruction storage are not eliminated.
- Add compiler-only `compilerPackedRetire(buffer, keepCapacityBytes)` in both native and VM runtimes. Retire private mutable numeric buffer contents and detach oversized external backing blocks through the existing collector unregister path; small buffers are retained for reuse. Frozen copies remain independent; stale arena epochs remain invalid. This is bounded backing-buffer reclamation, not an independently owned full graph heap or a promise of immediate RSS reduction.
- Focused Linux qualification: complete Go tests; Stage 0, Stage 1, Stage 2 builds and identical self-hosted IR; 48 strict optimized application executions; generic scope qualification; packed retirement, scope, and root-layout tests under both stressed collectors; ASan/UBSan retirement audit; serial/four-worker persistent arena parity. Bootstrap executables linked at -O0; optimized binary parity, complete nightly and cross-revision performance remain unverified. Strict corpus remains 278 entries. Retain Go Stage 0, VM, independent C runtime/GC and R15 adaptive nursery.
- The six R17 architectural closeout goals remain incomplete. Do not treat this preview as full packed storage, full unboxing, complete structural type identity, elimination of historical textual passes or independently reclaimable graph arenas.

<a id="phase6-r16-packed-cfg"></a>
## Phase 6 R16 packed CFG and call rewriting (development preview)

- Construct fixed-arity phi operands and predecessors directly in numeric arena storage. Call expansion and renumbering now use packed ID maps, operand spans and row streams instead of temporary integer arrays and string-keyed remap maps; fixed-arity private-object rewrites use direct emitters. Retain independent verification and fail-closed rejection.
- Consolidate self-hosted CFG analysis into a seven-lane packed scratch slab and two-word dominator intervals, reusing scratch lanes after predecessor indexing and DFS. Validate duplicate and nondominating phi edges. Go verification reuses immutable type references, checks phi predecessor membership in linear time and leases bounded zeroed definition/phi workspace. Go lowering shares published immutable signatures.
- Record checked cast target IDs before retiring the frontend spelling index; remove the unused recursive spelling-based lowering bridge. Resolve signature types once per declaration and retire parser-only indexes before AST pruning and edge compaction. Nominal ABI spellings remain for object symbols and other compiler consumers.
- Focused Linux qualification: Go tests, Stage 0/Stage 2 builds, byte-identical self-hosted IR, 72 strict optimized application executions, generic scope qualification, packed phi and existing verifier tests under both stressed collectors, and persistent worker parity (serial/four lanes, both collectors). Native bootstrap executables linked at -O0; optimized binary parity, full nightly and cross-revision performance are not yet qualified. The strict corpus preflight remains 278 entries.
- Complete integer unboxing, migration of remaining managed records, independent worker-local bulk reclamation and the historical Go reference emitter's text-based GC and synchronization passes remain outstanding. Keep the validated R15 adaptive nursery unchanged.

<a id="phase6-r151-corpus-hotfix"></a>
## Phase 6 R15.1 strict corpus qualification hotfix

- R15 macOS passed 72 gates including optimized bootstrap parity and the nightly execution suite. Strict coverage stopped before emission because the expected 277 entries excluded the new `bench/scoreboard/nursery_retained.tj` workload. Update both qualification runners to 278 and check the explicit expected count before expensive builds. Retain fail-closed behavior and all strict emission checks.
- All four macOS performance suites passed; both compilers emitted identical IR across the 12 comparison configurations. The 2 MiB adaptive nursery remained at 2 MiB for churn and grew to 2.5 MiB for retained objects. No compiler or runtime source changes in this hotfix.
- Full strict coverage and subsequent enabled integration gates remain to be run on macOS.

<a id="phase6-r15-packed-operands-nursery"></a>
## Phase 6 R15 packed operands and adaptive nursery (development preview)

- Reserve graph-local packed operand spans before lowering nested expressions, then fill numeric IDs directly for variable-arity calls, array/map construction, aggregates and runtime operations. Verify that reserved slots were filled and preserve graph epoch checks. Compact clones and exception-phi remaps reuse packed numeric storage.
- Preserve bounded worker-local type interning metadata across graph retirement; retire all graph rows and operands, invalidate old handles and cap cached names at 1024. Persistent reuse across waves remains opt-in. Qualify serial/four-worker IR parity in both collectors.
- Use structural IDs for self-hosted assignment checking and native signature/collection lowering; Go indexed assignment uses interned collection nodes. Nominal spelling bridges and legacy textual reference transformations still remain. Global integer unboxing and independent worker bulk reclamation are not complete.
- Replace allocation-rate nursery growth with sustained survival/retention-driven growth, shrink on sustained low survival, and bound the adaptive budget by a floor and configurable cap (`TJ_GC_NURSERY_MAX_BYTES`, default twice the initial nursery budget, subject to existing compiler memory limits). Major collections reset the sample streak; existing old-generation pressure checks and stress behavior remain. The nursery budget is not a total process RSS limit. Fixed nursery behavior and default collector selection are unchanged.
- Add nursery telemetry, retained-object benchmarks and early sanitizer/packed-lowering/worker-parity gates. Preliminary Linux measurements: adaptive 2 MiB nursery remained at 2 MiB on short-lived churn (~7.27 MiB RSS); on a 32768-object live ring, it grew to 2.5 MiB and used ~41 MiB RSS versus ~69 MiB for fixed 2 MiB, with a runtime cost. These are workload-specific measurements, not universal defaults.
- Focused Linux validation: Go tests, Stage 0/Stage 2 differential applications, generic scopes, packed IR stress tests, worker parity, ASan/UBSan policy unit and byte-identical self-hosted IR. Native bootstrap compilers were linked at -O0 due to the execution limit; optimized binary parity, full nightly qualification and cross-revision compiler timing remain unverified.

<a id="phase6-r133-diagnostic-hotfix"></a>

## Phase 6 R14 scalar lowering and nursery profiling (development preview)
<a id="phase6-r14-scalar-lowering"></a>

- Replace managed `SIRStmtResult` records with a native integer return contract: nonnegative continuation block, -1 terminated, -2 rejected. Migrate scoped statements, function and method candidates, and top-level emission together.
- Unreachable-block remapping writes operand and predecessor IDs directly into the graph-local packed slab and reuses the existing numeric type code. No temporary managed operand/pred arrays for the copied row. Independent verification still gates publication.
- Add an early scalar statement ABI check and nested-loop, structured-effects and CFG-call execution gates to consolidated qualification.
- Add `tests/native_gc_nursery_profile.py` to measure identical generated churn code with full GC and multiple fixed/adaptive nursery sizes, collecting timing, peak RSS, and separate allocation/GC profiles. R13.3 comparison forced a 32 MiB nursery; do not infer a default-collector regression from that alone. No collector defaults changed.
- This is incremental work. Complete type identity, legacy textual passes, integer unboxing, worker-region reclamation, runtime OOM and asynchronous HTTP migration remain open. Performance targets require controlled cross-revision measurements.

## Phase 6 R13.3 diagnostic qualification hotfix

- R13.2 macOS passed 63 consolidated gates, then failed nightly at the propagation golden comparison. Both compilers correctly rejected the reserved identifier; Stage 0 included an optional temporary source path before the same line/column diagnostic.
- Normalize only the temporary `.tj` source prefix preceding a `TJ:line:column:` diagnostic in the propagation suite and its golden comparison. Keep verdicts, locations and diagnostic content intact. Add an early focused regression gate. No compiler or runtime changes.
- Full macOS nightly and cross-revision performance qualification remain outstanding.

<a id="phase6-r132-https-hotfix"></a>
## Phase 6 R13.2 HTTPS qualification hotfix

- R13.1 macOS passed 62 gates and failed the nightly gate in `native_web.py`: the untrusted certificate correctly produced a native TLS exception but the test expected the old hexadecimal transport error prefix.
- Validate clean TJ exception status, absence of a response, native TLS diagnostics and absence of an HTTP request at the server. Retain trusted certificate binary response and wrong-host checks. Add a focused early HTTPS client gate before nightly execution. No compiler, library or runtime behavior changes; certificate verification remains enabled.
- Focused Linux HTTPS qualification passed all three cases using each existing R13 compiler build. Full nightly and comparative performance measurements remain outstanding.

<a id="phase6-r131-tracker-hotfix"></a>
## Phase 6 R13.1 tracker hotfix

- R13 macOS qualification stopped at enabled-selfcheck-execution: 59 gates passed, one failed. Six network and tracker fixtures failed on both compilers because `private fn btHttpTrackerBody` was declared in an unnamespaced library. Remove the invalid modifier, following the existing library declaration convention; no language or runtime semantics change.
- Add early focused strict network/BitTorrent checks and local HTTPS tracker integration to consolidated qualification. Linux R13 compiler builds passed all 12 focused fixture compilations and 48 GC-matrix executions, plus both HTTPS tracker integrations. Full macOS nightly and cross-revision performance qualification remain outstanding.
- Retain the binary HTTP migration and all R13 compiler changes. No new performance improvement claimed.

<a id="phase6-r13-compiler-runtime"></a>
## Phase 6 R13 compiler and runtime (development preview)

- Retain typed array expression structural IDs in the self-hosted AST; check and lower typed array expressions without reparsing a type spelling after the reverse name index is retired. Other expression and legacy generic/callable consumers remain to migrate.
- Remove redundant root-file lexing from the Go CLI except for token display. Use contiguous predecessor and dominator child arenas in the Go verifier, a preallocated cycle queue, and validated single-block CFG/poll fast paths in both compilers. Complete packed instruction storage, unboxing, independent worker reclamation and removal of reference text transforms remain outstanding.
- Add `httpsGetRaw(url,agent)` returning a two-element native value array containing integer HTTP status and immutable binary body; transfer errors use the exception channel. `http::get`, `http::getResult`, `http::getWithAgent` and synchronous tracker requests use it. Legacy hex builtins, asynchronous tracker job replies and the bencode library's hex input remain for compatibility. Extend local HTTP tests for binary, empty, non-2xx and invalid URLs with both GC modes.
- Harden formatter growth arithmetic/reallocation and check struct allocation results. Infallible constructors/formatting fail fatally rather than silently dereference null; the complete fallible-ABI OOM migration remains open. Extend sanitizer audit for raw HTTP error semantics.
- Add `tests/native_compilation_profile.py` (same-input, alternating wall/RSS trials and separate allocation/GC profile, hashes and raw logs) and `tests/native_churn_revision.py` (2x2 compiler/runtime crossover on the exact scoreboard workload). The consolidated script runs a short compiler profile smoke gate. Use `--require-profile` when both revisions support telemetry. Go counters and TJ managed payload counters are not directly comparable; compare like-for-like implementations. No performance win is asserted.
- Linux targeted validation includes Go unit tests, self-hosted IR reproduction, HTTP binary/status/error tests and sanitizer audit. Full nightly and quiet same-Mac performance qualification remain outstanding. Preserve Stage 0, VM, independent C runtime and GC and strict retained defaults.

### Dedicated benchmark commands

After bootstrap, compare old and new self-hosted compiler executables on one common source tree:

```sh
python3 tests/native_compilation_profile.py /path/to/old/tjc-stage2-rebuilt /path/to/new/tjc-stage2-rebuilt --trials 3 --require-profile --report-json verification/compiler-revision.json
python3 tests/native_churn_revision.py /path/to/old/tjc-stage2-rebuilt /path/to/new/tjc-stage2-rebuilt --baseline-runtime /path/to/old/runtime/tj_runtime.c --trials 7 --report-json verification/churn-revision.json
```

Run on an idle machine; report all raw trials. The compilation benchmark measures emit-ir, not linking or application execution; Go pause time excludes concurrent GC CPU work. Profile runs are separate from timed runs. Crossover links each emitted IR against each runtime, verifies the same result and records allocation sites. A timing difference is not proof of increased allocation volume.

<a id="phase6-r12-architectural-migration"></a>
## Phase 6 R12 architectural migration (development preview)

- Replace both legacy postfix `?` propagation token passes with parser-owned statement AST lowering at the lexical block boundary. Remove the per-file 64-statement cap; preserve evaluation order, original binding scope, failure payload, invalid-tag checks and `finally` cleanup. The current syntax remains `let/var name = expression?` in a sum-returning function. Direct free-function return types are resolved within the module; arbitrary cross-module/method/callable operand inference and the remaining token-sugar migrations are not complete.
- Preserve the checked Go structural type pool for native lowering and use collection child IDs in both compilers. Self-hosted declaration and signature lowering uses numeric IDs directly; typed expression spellings still have a compatibility bridge after early retirement of the reverse type-name index. Full structural generic identity in every consumer and numeric target IR storage remain outstanding.
- Add Go `VerifyFast` for callers that do not consume use counts; keep exactly the same validation and diagnostics. This removes a redundant map, not all verifier allocations. The historical reference emitter shares parallel ABI declaration definitions with the retained emitter, but its textual root, scalar and synchronization transformations remain.
- Harden native map rehash and vector growth: overflow checks, preserve old table on failure, commit each successful reallocation safely and keep logical capacity unchanged until both key/value vectors have grown. Fallible index assignment throws on failure; nonfallible construction aborts with an explicit diagnostic. Check curl buffer growth and hex size arithmetic. A complete OOM audit and direct typed HTTP runtime ABI are not complete.
- Add `http::getResult(url)` with `Result[http::ClientResponse,string]` and decoded transport errors. Keep `http::get` and the existing low-level status/hex ABI compatible. Add local HTTP success/error qualification; extend sanitizer audit with map growth, invalid capacity and HTTP size overflow, plus forced generational GC.
- Retain Go Stage 0, VM, independent C runtime and GC, reference backend for diagnostic comparison, and strict retained defaults. Preserve R10 adaptive admission, region controls and frontend retirement; no new performance claim or complete worker-local bulk reclamation. Use `scripts/test/qualify-consolidated.sh nightly --platform-format` for macOS qualification.

<a id="phase6-r11-architecture-hotfix"></a>
## Phase 6 R11.1 architecture qualification hotfix

- Fix the obsolete `ASTStore.typeOwners` reference in the Architecture II regression test. Preserve compact structural interning and test distinct owners, aliases and ordered type arguments instead of restoring a redundant column.
- macOS R11 evidence: 57 passed consolidated gates, one failed nightly gate at the obsolete model test; later nightly gates were not reached. Both default and feature-enabled bootstrap IR and binary parity passed.
- No compiler/runtime implementation or default policy changes in this hotfix. Full macOS nightly qualification remains outstanding.

<a id="phase6-r11-audit"></a>
## Phase 6 R11 compiler and runtime audit (development preview)

- Extend numeric parser token/position access for ordinary statements and identifiers, and reduce repeated managed-instruction and root-verification queries. Go indexing checks use canonical collection shapes. The full numeric IR migration, allocation-free verifier, independent worker allocation regions and earlier metadata retirement are still incomplete; the R10 adaptive worker policy remains opt-in and is not newly performance-qualified.
- Fix legacy scalar signature/name confusion and report malformed root IR as a diagnostic instead of panicking. The historical reference emitter still uses text transforms and coarse synchronization; strict retained compilation remains the default. The `?` AST replacement and removal of both token passes are outstanding. Add token-sugar fuzz coverage.
- Use explicit graph-seal flags, overflow-checked capacity growth, deterministic invalid-file errors, named libcurl constants and consistent HTTP failure strings. `httpsGetHexWithAgent(url, agent)` supports an explicit HTTP agent; the tracker selects its own agent in `lib/bittorrent.tj`. Go VM socket state is instance-owned. The old hex protocol is retained for compatibility; a typed Result API is outstanding.
- OOM policy: required collector metadata and compiler-internal graph-seal allocation failures are fatal with diagnostics; optional collector index shrinking may keep the existing index. Module-global user allocation failures throw when error allocation is possible; failure to allocate a value/error box is fatal. Other allocation sites still require a complete policy audit. No universal recoverable OOM claim.
- Use `scripts/test/qualify-consolidated.sh` as the maintained release qualification entry point. Historical helper scripts remain implementation details and focused regression tools. Preserve Go Stage 0, the VM, the independent native runtime and strict backend defaults.
- Linux validation: Go tests, independent self-hosted IR reproduction, R10 parser differential checks with forced GC. No full release qualification or new performance claim.

## Phase 6 R10 native parser and worker admission (development preview)

- Use native packed parser cursors and numeric token handles for expression parsing; preserve token-storage and diagnostic parity.
- Pack conditional-use indexing, avoid temporary span copies, retire parser references and honor optional worker-local slab retirement.
- Qualify an improved opt-in auto policy with workload threshold, six-worker cap and memory-aware admission. Serial default retained.
- See `CHANGELOG.md#phase6-r10-native-parser` for scope and remaining limitations.

## Phase 6 R4 compiler memory and allocation optimization (development revision)

- Share immutable compiler struct metadata and reuse short string buffers; extend numeric AST/IR indexing, SSA scratch reuse and raw integer formatter lowering in both compilers.
- Add cache, raw formatter, memory-policy and R4 execution qualification. Retain R3 blocking-pool correction and GC defaults.
- See `CHANGELOG.md#phase6-r4-compiler-memory` for measured results and limitations.

## Phase 6 numeric SSA arena and runtime security (development preview)

- Replace self-host mutable instruction objects with packed graph-owned numeric rows and operand buffers. Add checked copy/reset boundaries and experimental stack-root elision.
- Harden secrets, sessions, child environments, socket descriptors, TLS, file access and randomness. Add integer operator ABI, UTF-8 cursor and compiler-only cache builds.
- See `docs/COMPILER.md` for compatibility changes, limitations and qualification.

## Phase 6 transactional IR streaming and packed root scratch (development preview)

- Stream retained module IR directly to a coordinator-owned temporary file; commit by rename only after complete output. The buffered writer remains available with `TJ_COMPILER_STREAM_IR=0`.
- Add opt-in compiler allocation request and payload counters at load/parse, check, instruction lowering, indexing/effects and rendering boundaries (`TJ_COMPILER_ALLOC_TRACE=1`).
- Store root proof queues, visited marks and last-use information in reusable packed buffers. Block stamps eliminate the full per-block last-use reset. Preserve the independent root verifier and all safepoints.
- Format the indentation prefix directly into fixed-width target records, avoiding an extra string per instruction; cache packed weights during stable lane sorting.
- Preserve ordinary strict module IR declaration identity by emitting the new internal stream declaration only for modules that call it. A previous compiler cannot compile the new driver source, so benchmark a frozen source from the SSA-storage revision on both binaries.
- This is a partial optimization revision, not a complete mutable SSA arena rewrite or full interprocedural root elimination.

## Phase 6 SSA operand storage and CLI correction (development preview)

- Inline packed operand and predecessor span descriptors in mutable SSA instructions; add fixed-arity zero/one/two operand emission paths.
- Reuse root-analysis buffers within a function; avoid unnecessary graph reconstruction when no root clear is needed; stage final rendering one function at a time.
- Normalize legacy Stage 2 shorthand through the explicit build parser; reject invalid arguments with usage and exit 2; make retained profiling output opt-in in both compilers.
- Focused Linux validation: self-host IR reproducibility, CLI build/error tests, Go tests, packed model check; full source and execution qualification pending. Two-trial pre-CLI benchmark is preliminary. Full packed instruction records, true bulk-reclaiming arenas, and streaming-to-file emission remain incomplete.

## Phase 6 packed call metadata and verifier scratch (development preview)

- Compact retained call records into three packed uint32 words (position, block, checked bit) and a target-name vector; verify packed record coverage and bounds during finalization.
- Replace repeated whole-tape target CFG scans with one shape scan and packed branch/phi work lists; retain all prior label, terminator, operand and predecessor validation.
- Reuse private SSA operand-type and root-clear verifier scratch arrays; hoist packed span length and avoid an extra checked-bit write in the final call index.
- Add branch-only malformed-tape fixtures in both retained operand representations and a paired strict same-input benchmark with raw phase/RSS reports.
- Partial progress in 6.4, 6.5, 6.16, 6.17 and 6.11; no full mutable SSA storage replacement, unboxed compiler rewrite or bulk arena reclamation is claimed.

## Phase 6 compiler worker stack correction (development preview)

- Explicitly provision compiler pthread leaf-worker stacks to at least 4 MiB, preserving larger platform defaults and guard pages; leave ordinary application pools unchanged.
- Add actual-stack assertions to the worker-cap unit and a Linux 512 KiB default-stack fault injection option to the strict auto-worker self-host regression. Re-run native macOS qualification before certifying the release.
- Preserve the YAML representation graph and safe constructor, strict native lowering, independent GC, and Go Stage 0.

## Phase 6 scheduler stability and YAML corrections (development preview)

- Bound compiler pthread leaf pools to admission; reduce outstanding lowering work, planning overhead, and retained intermediates. Compact AST edges by default, with a reversible benchmark switch.
- Expand safe YAML parsing for multiline scalar folding, indentation, explicit string keys, tag handles and anchor ordering. Pinned upstream projection audit: 357/373 evaluated cases pass per compiler, including all 94 invalid-input rejections; 29 event/graph cases untested. Full YAML 1.2.2 conformance remains open.
- Add a worker-cap unit and auto self-host qualification with actual pool widths and return codes; preserve the frozen Phase B baseline.

## Phase 6 lowering and YAML stream development preview

- Use numeric arithmetic/assignment opcodes, short-circuit root-existence queries, immutable registered signature spans and direct packed signature construction.
- Deduplicate empty checked-AST parameter vectors; use a packed remap in the optional edge-compaction pass.
- Lower fresh candidates in bounded, weighted worker waves, with ordered coordinator publication and the existing RSS admission guard. Pack scheduling metadata; expose reference ablations for parallel lowering and lane balancing.
- Add bounded safe YAML document streams, core scalar/collection tags and multiline flow collections. This is still a JSON-compatible YAML 1.2 subset, not complete conformance.
- Add same-input worker/edge-compaction benchmarks and an independent YAML JSON-projection audit. Do not treat changed workloads, admitted workers or a single benchmark trial as proof of a speedup.

## Phase B global and arena preview

- Strict retained native compilation is the default in both CLI compilers. Explicit reference diagnostics remain available.
- Typed, initialized mutable module globals now lower to rooted nominal cells, including public/private namespace bindings and VM parity.
- Dense numeric verifier definitions and structural type IDs, shared native verifier/columnar type arena, and independent repeated-argument borrow dependencies.
- Source-global, alias-edge, columnar and fresh-process packed/reference memory benchmarks. This remains a development preview; see `CHANGELOG.md#compiler-history-phase-b-global-arena-preview`.

## Phase B closeout development preview

- Add opt-in native packed target operands, bounded borrow-origin analysis, alternative root coloring, internal GC-rooted module slots and explicit strict CLI selection. Add slot and interactive AppKit tests; the full architecture release certificate remains blocked. See `CHANGELOG.md#compiler-history-phase-b-closeout-preview`.

## Strict retained dispatch and full corpus emission preview

- Extend both compiler registries for checked interface and superclass relationships, typed retained interface dispatch, static calls, long generated type names, executable module statements and generic enum constructor bindings. Preserve the Go compiler and independent runtime. Strict emission now covers the complete 265-entry corpus on both Linux compiler generations. Add focused strict execution, self-check and desktop/web integration suites; full release qualification remains blocked. See `CHANGELOG.md#compiler-history-strict-dispatch-preview`.

## Strict CFG and dynamic map qualification preview

- Add verified dynamic map keys, exception-region exit separation, unreachable CFG repair and fail-closed retained-path evidence. Exercise seven previously rejected entries in both compilers across full/generational GC modes. Full strict release is still blocked. See `CHANGELOG.md#compiler-history-strict-cfg-preview`.

## Retained module optimization preview

- Cache retained operand spans, reuse scratch vectors, add a compiler-internal byte formatter, defer direct native function signatures and runtime declarations, and broaden conservative alias proofs. Native strict retained modules are supported; the full Stage 0 release gate remains blocked. See `CHANGELOG.md#compiler-history-retained-module-optimization`.

## Retained target instruction preview

- Retain packed native target instruction records through module effect and control-edge finalization, including the C entry wrapper. Add strict native tape validation, conservative transparent alias proofs in both compilers, and retained/reference differential tests. See `CHANGELOG.md#compiler-history-retained-target-preview` for limitations; full strict release remains blocked.

## Indexed backend migration preview

- Fuse self-hosted mandatory error and parallel-runtime passes using packed call identities, numeric effects and planned escape edits; extend verified typed numeric conversions and contextual empty containers in both compilers. Add per-pass profiling, ablations and controlled native comparison. See `CHANGELOG.md#compiler-history-backend-migration-preview` for remaining textual paths.

## Architecture V structural preview

- Broaden dependent generic AST specialization and typed lowering, enforce structural descriptor registration and resolved binding lookup, and separate module draft lifetime from LLVM finalization. See `CHANGELOG.md#compiler-history-architecture-v-structural-preview` for remaining compatibility paths.

## Architecture V critical performance preview

- Bounded compiler-only immutable managed value cache, typed packed writes, packed AST metadata, extended AST specialization, and experimental direct packed lexing, edge compaction and chunk-line LLVM processing. Added cache ablation, differential qualification and per-stage bootstrap timing. See `CHANGELOG.md#compiler-history-architecture-v-critical-preview` for remaining migration scope.

## Architecture V compact compiler preview

- Shared packed AST child/alternate arenas, experimental packed parser tokens, typed packed reads, conservative class/interface AST specialization and line-based LLVM pass pipeline. See `CHANGELOG.md#compiler-history-architecture-v-preview` for limitations and scalability qualification.

## Architecture III generic AST preview

- Bounded declaration-AST specialization, hygienic value names, explicit receiver-directed instance methods, direct structural descriptors and checked scalar/context inference in both compiler frontends. Legacy dependent specialization and backend-wide symbol IDs remain open. See `CHANGELOG.md#compiler-history-architecture-iii-generic-ast-preview`.

## Language architecture foundation preview

- Canonical structural type IDs in checker bindings/signatures, parser-owned tuple unpacking, independent physical GC root-layout validation, and differential composition tests. Go compiler and VM remain in-tree. See `docs/COMPILER.md` for remaining milestones.

## Phase 6 compact frontend and root handoff preview

- ASCII byte lexer and conservative template preflight with reference switches.
- Inline immutable packed vectors, shared empty operands and indexed emission tables.
- Shorter scanner/candidate lifetimes and reusable root-clear scratch.
- Unused parameter/result root handoff and expanded bounded CFG coloring in both compilers.
- Reproducible multi-size comparison reports and corrected stale division fixture.

## A–K closeout / Phase 6 restart preview

- Fix direct scalar widening in both native compiler fallback emitters; add side-effect regression.
- Avoid overflow false positives in `math::isclose`.
- Add bounded static PNG/JPEG image decoding, geometry/layout helpers and expanded GUI qualification.
- Remove redundant pointer argument formatting/repacking for array/map literals and self-host print lowering.
- Resume optimization with explicit unresolved language, protocol and GUI platform carryovers.

## Phase J/K native GUI preview

- Independent native AppKit/X11 backend with typed TJ layout, widgets and callback dispatch; Linux Xvfb qualification, macOS pending.
- Permanent sanitizer import-path correction.

## Phase I hardening and Phase G exact finite accumulation

- Correct nested writer/reader locking of sequenceLen in both native compilers; add parallel callable-array regression.
- Add bounded DNS workers, reusable TLS contexts, scoped client sessions and mutual TLS; validate chunk extensions and integrity trailers.
- Add typed generated JSON serializers, incremental single-document parser, multipart upload parsing, explicit owner-only session checkpoints, authorization, public gzip and web testing utilities.
- Improve HTTP scratch reuse and exact route dispatch; add sustained load, malformed framing and close-code tests.
- Implement exact finite mean and sumprod in TJ; add rational math oracle. See docs/LIBRARIES.md for limits.

## Phase G/I native libraries follow-up

- Implement checked factorial, integer square root and absolute value directly in TJ; improve mean overflow handling and sumprod precision using existing math primitives.
- Add typed numeric TCP streams, IPv4 loopback listener/accept, strict bounded JSON document access and construction, HTTP request framing and exact-path callable routing.
- Add a loopback development server and verified HTTP/HTTPS GET adapter over the existing native client, with local binary, malformed HTTP, JSON, and TLS tests.
- Include the postfix propagation edge suite and normalized compiler-specific diagnostic baseline. No propagation semantics changed.
- Keep the existing native runtime, BitTorrent and GUI dependencies; no new bundled dependency.

## Phase G native mathematics preview

- Add namespaced native binary64 and checked integer math functions, typed errors and Python-oracle qualification.

# A–F remaining-work language and safety preview

- Compound generic constraints, nested expression and restricted statement lambdas, explicit shared capture cells.
- Module privacy checks, linear Unicode iteration, conservative interprocedural exception effects and prioritized bounded peer retry.
- See `CHANGELOG.md#compiler-history-phase-af-remaining-preview` for limits and qualification.

# A–F constraints and adaptive discovery preview

- Adaptive bounded dual-stack handshake pool and earlier DHT fallback; additional protocol and download-limit checks.
- Structural inference, single nominal interface constraints, scoped callable invocation and snapshot closures, file-local namespace import aliases.
- Cross-compiler language regressions and stalled-peer integration regression. See `CHANGELOG.md#compiler-history-phase-af-constraints-adaptive-preview` for scope and limitations.

# C–E language preview

Restricted generic inference and result propagation, 0–8 argument/void callable interfaces, expression-bodied lexical snapshot closures, and opt-in qualified module namespaces. See [scope and qualification](CHANGELOG.md#compiler-history-phase-cde-language-preview).

# A–D safety preview

See [revision notes](CHANGELOG.md#compiler-history-phase-ad-safety-preview). Includes typed sparse peer and multi-web state, checked integer division, generic result composition, two-target tuple assignment. A–D remain open.

# Phase 6 generic functions preview

- Explicit generic templates, typed pairs, unary callable objects and bound captures in both native compilers.
- Recursive aggregate checks, checked field access and indirect-call exception propagation.
- Lazy typed block slots and typed rarest-first coordinates.
- See `CHANGELOG.md#compiler-history-phase6-generic-functions-preview` for scope and qualification.

# Language core preview

- Checked concrete downcasts, typed catches, finally, sequence for-each, VM exception parity, generated Unicode 15.1.0 mappings, and shared receiver method registry. See `CHANGELOG.md#compiler-history-phase6-language-core-preview`. Phase 6 optimization remains open.

# Phase 6 language safety preview

- Strict private-array bounds and map absence semantics across optimization paths.
- Native exception propagation edges and unique nested-handler labels.
- Explicit optional BitTorrent state lookups.
- Length-aware text containing U+0000; checked external C-string boundaries.
- Expanded generated free-builtin registry and cross-compiler safety tests.
- Phase 6 optimization remains open and paused. See `CHANGELOG.md#compiler-history-phase6-language-safety-preview`.

# Phase 6 IR qualification preview

- Restore missing GC loop safepoint calls; strict common-input benchmark diagnostics.
- Numeric aggregate type metadata, compact IR type tags and packed operand vectors.
- Scoped planning/renderer arenas, earlier graph release, optional cost-balanced IR lanes and runtime lock contention counters.
- See `CHANGELOG.md#compiler-history-phase6-ir-qualification-preview` for qualification commands and incomplete architectural scope.

# Phase 6 indexed epochs preview

Native compiler AST integer handles, source type IDs spanning imports, phase-boundary arena retirement, private parallel clone proposals and adaptive major sweep. See `CHANGELOG.md#compiler-history-phase6-indexed-epochs-preview` for scope, configuration and qualification limitations.

## Phase 6 broader allocation and scalability preview

- Expanded managed-array placement, continuation-free escape regions, bounded CFG root coloring and identical-edge barrier proofs in both compilers.
- Dense verifier tables, reusable root scratch, reduced specialization copying, ordered cost-weighted parallel work and bounded worker recovery.
- Opt-in adaptive major-index refresh experiment; reference collector defaults preserved after mixed performance results.
- See [scope, tests and limitations](CHANGELOG.md#compiler-history-phase6-scalability-preview).

## Phase 6 call optimization preview

- Reduced private specialized signatures, including zero-parameter clones, without removing argument side effects.
- Bounded scalar recursive/effectful-call and division/remainder CFG inlining; pure constant evaluation remains conservative.
- Exact acyclic edge facts and signed comparison implications; sparse path data and private-pass rejection gates.
- New native differential, generated stress and mixed compiler benchmark; see [scope and validation](CHANGELOG.md#compiler-history-phase6-call-optimization-preview).

## GC tuning and qualification preview

- Compact native GC headers (80 bytes on Linux LP64), permanent old generation tags and opt-in bounded adaptive policy.
- Separate minor/major worker tuning histories and exact major index hints.
- Verified static fresh-map and identical private field-store barrier elision in both compilers.
- Expanded GC policy/index/static-proof oracles, throughput/latency/RSS benchmarks and qualification script. Full GC remains the default.

# TJ changelog

## Phase 5 traced CFG allocation preview

* Private managed-reference fields are stored in verified, GC-scanned frame slots.
* Multi-block struct and scalar-array placement, conditional terminal-region materialization, and caller-root lifetime shortening in both compilers.
* New native differential, verifier, generated stress and allocation-counter benchmark suites.
* Runtime and public ABI unchanged; [scope and verification](CHANGELOG.md#compiler-history-phase5-traced-cfg-preview).

## Phase 4 extended CFG call optimization preview

* Deterministic reusable scalar CFG specialization, cache and bounded cloning in both compilers.
* Sparse executable-edge constant propagation, unreachable block removal, bounded multi-block inlining and private-array elimination across constant CFG paths.
* Scalar candidate caching, expanded regression and equivalent-work benchmark.
* See [scope and verification](CHANGELOG.md#compiler-history-phase4-extended-call-optimization).

## Phase 4 bounded call optimization preview

* Verified scalar constant evaluation, constant-argument call-site specialization, and budgeted inlining in both compilers.
* Bounded acyclic call-chain propagation and a second private-array scalar replacement pass.
* Independent no-profile controls, native differential fixtures and an equivalent-work benchmark.
* See [scope and validation](CHANGELOG.md#compiler-history-phase4-call-optimization-preview).

## Structured scalar and managed-array preview — native arithmetic update

* Structured loops, dominance, phi nodes, scalar float/Boolean lowering and managed scalar arrays in both compilers.
* Explicit managed roots and private-array scalar replacement.
* Safe native signed division/remainder; matching runtime and embedded runtime.
* Both parsers accept numeric `*=`, `/=` and `%=`; native arithmetic profile tests.
* General managed structure/class/map lowering remains on the reference path.

## Structured IR architecture preview — development revision

* Centralized compiler profiles (`-O0`, `-O1`, `-O2`, `-O3`, `-Os`) in both compilers.
* Introduced verified structured scalar IR, basic blocks, stack slots, typed
  direct calls and definition/use locations, with reference fallback.
* Fixed aggregate compound assignment order, self-hosted model map handling,
  and the legacy private-array mutation matcher for the corrected order.
* Reorganized build and test scripts with compatibility entry points; separated
  historical verification artifacts and removed an unused invalid torrent patch.
* Added profile/IR differential tests and an equivalent-work benchmark.

See [architecture preview](CHANGELOG.md#compiler-history-structured-ir-preview) for scope
and limitations. Earlier releases are in [historical changelog](CHANGELOG.md#historical-release-history).

### Phase 6 packed compiler preview

- Packed 32-bit AST scalar columns, immutable publication, numeric binding and verifier type tables, and earlier dead scope/payload release.
- Opt-in compiler arenas partition persistent and scratch phases, with a configurable reserved slab budget and safe fallback.
- Added packed storage/arena/VM parity regression and common-input old/new compilation benchmark. Full numeric semantic/IR types and packed AST edge lists remain follow-up work.

## Phase 6 language correctness preview (Phase 6 remains open)

- Both checkers enforce immutable bindings, lexical short declarations, conservative definite returns, typed arrays and statement boundaries.
- Direct index reads report errors, map absence is explicit via mapHas/mapGet, UTF-8 text positions use code points.
- Removed identified legacy-only BitTorrent wrappers, old resume reader and fake strings module; retain VM for testing.
- Shared fixed builtin signature registry, checker negative and execution tests, and embedded C runtime integrity checks. See docs/LANGUAGE_SPEC.md for limits.

### Phase 6 generic sessions preview

- Replace block ownership, live peer sessions and asynchronous tracker jobs with typed records.
- Make `toInt` and `mapInt` checked; move native ABI fallibility into generated metadata.
- Add explicit built-in generic `Result[T,E]`, `Option[T]`, and `T?` optional type syntax; migrate torrent and download outcomes.
- Add cross-compiler generic/strict-conversion tests and sanitizer fixture. General user-defined generics remain pending.

## Phase I concurrent web preview

- Persistent loopback listener, typed readiness deadlines, bounded connection tasks, graceful drain and cancellation cleanup.
- Optional OpenSSL 3 client/server TLS streams, native secure randomness; no required provider for non-TLS programs.
- HTTP keep-alive/pipelining and strict chunked framing, parameter/query routing, guards/filters, typed JSON and NDJSON, static asset allowlists, escaped templates/forms, cookies/sessions/CSRF/CORS helpers, SSE and bounded server WebSockets.
- Extended loopback integration, equal-work throughput/latency/RSS benchmark and portability correction for propagation diagnostic paths. See `docs/LIBRARIES.md` for limitations and test commands.

### Expanded Phase J/K preview

- Multi-window native GUI, retained canvas, font measurement, image tiles, clipboard, desktop file dialogs, resize anchors, scrollable logs, lists, shortcuts and worker mailbox.
- Optional Developer ID signing helper.
- Independent native Torrent GUI with bounded child-process output, status and termination.
- Real X11 rendering/event tests, GUI API benchmark and relocation tests.
- Remaining Windows, Wayland, advanced text/layout/accessibility and target qualification gates documented explicitly.

## Maintainability and correctness gate

- Split and formatted the native runtime sources; retain a checked generated amalgamation.
- Separate generated Unicode and builtin LLVM declarations from editable source.
- Compile-time numeric map-key widening; explicit snapshot-capture diagnostics.
- Default loopback Host validation and targeted session-cookie parsing.
- Consolidated test orchestration, native-only pinned-seed rebuild route, three-workload Clang scoreboard.
- Pause further compiler experiments pending frontend/type/IR migration qualification.

## Unified typed pipeline completion preview

- Expanded verified collection/index/aggregate/compound lowering, compact dominators, signature reuse, and removal of the expanded native render body cutoff.
- Mandatory fail-closed strict source-release bootstrap; explicit preview packaging only while compatibility paths remain.
- Expanded-mode scalability and native performance qualification options.

### Typed backend closeout preview

- Complete self-host source-body lowering with explicit dynamic equality,
  managed exceptional returns, task spawn and NUL-safe typed string literals.
- Direct C entry metadata and ordered module records bypass whole-module
  text import on fully direct modules; compatibility and strict unified
  release rejection remain intact.
- CFG-proven redundant loop poll removal, single-pass borrow facts, and
  expanded raw-write ablation parity. Added expanded nightly driver and
  scalar poll qualification.


<a id="phase6-r10-native-parser"></a>

# Phase 6 R10 — native parser cursors and adaptive worker admission (development preview)

Baseline: the qualified R9 numeric-results source. Retains Go Stage 0, VM, self-hosted TJ compiler and independent native C runtime/GC. No public language or ABI change.

## Implementation

- The recursive-descent `Parser` stores cursor and cached token index in two checked uint32 packed words (the cache index is encoded as index+1). `parserCursor`, `parserAdvance`, `parserPeekIndex`, `needIndex`, `takeIndex` use native integer results/arguments. Delimiters consumed solely for validation no longer materialize `Token` objects. Direct prefix and infix expression handles index immutable token columns or the legacy token vector; node creation reads source coordinates directly. The general template expansion pipeline still uses legacy Token objects, and interpolation adapts the handle to its existing token interface. No change to EOF clamping, typed array rewind, or existing diagnostic policy. The token index is bounded by the existing uint32 packed domain.
- The conditional scalar optimizer uses packed per-value use heads/tails and next/block columns; insertion order and duplicate use edges are preserved. Cross-arena instruction copies in CFG inlining no longer allocate transient span objects or copy operands twice; skipped caller instructions are not appended. The private identical-edge pass delays its empty instruction sentinel until an actual owner exists. Full numeric lowering and allocation-free verifier migration are not asserted complete.
- Parser token streams, expanded token vectors and cached token references are explicitly retired at the completion of parsing. AST text and coordinates remain rooted through the AST. Legacy template context may retain token records intentionally.
- Optional worker-local slab retirement now runs at candidate and fresh-lowering boundaries even if the general IR arena option is disabled. The ordinary GC retains ownership of published/escaping allocations; these are not independent heaps or unconditional local reclamation. Default slab policies unchanged.
- `TJ_COMPILER_WORKERS=auto` uses a conservative workload threshold of 256 functions before activating the worker pool, up to six CPU-available workers, 768 MiB default admission budget and 64 MiB initial lane estimate. Explicit budget/count controls and the dynamic measured-peak reserve remain in effect; the budget is an admission estimate, NOT a hard RSS cap. `TJ_COMPILER_R10_AUTO=0` restores the legacy 512 MiB budget/128 MiB lane estimate/8-function threshold for auto. Unset worker mode is still serial. Default early memory reclamation and native aggregate ABI are unchanged.

## Qualification

```
bash scripts/test/qualify-consolidated.sh fast --platform-format
bash scripts/test/test-r10.sh STAGE0 STAGE2 R9_COMPILER R9_SOURCE_TREE
```

The new parser gate tests object tokens, packed token conversion, direct packed lexing, a long token stream beyond the dense integer cache, Unicode interpolation, typed arrays and generic expansion. It compares IR, executes both collectors with forced GC and checks stable malformed-input diagnostics. It inspects the actual self-hosted IR for native cursor operations and absence of direct integer boxing in the tested functions. The resource test checks automatic admission bounds, budget override and legacy ablation. The worker-policy benchmark tests small/medium serial admission, large actual parallel participation and a 128 MiB constrained budget. Timing trials and traces are separate.

The serial allocation comparison uses frozen R9 input and identical output flags. Linux observed 1,846,255 -> 1,621,438 managed allocation requests, 291,311,575 -> 278,694,512 requested payload bytes, 257,242 -> 34,876 noncached integer allocations, 136.02 -> 121.51 MiB median peak RSS. All eight IR hashes matched. The 1.5M allocation target, full numeric frontend/IR conversion, fully allocation-free verification, and independently reclaimed worker heaps are still open. This preview does not assert full nightly qualification or default parallel qualification.



<a id="phase6-r9-numeric-results"></a>

# Phase 6 R9 — Numeric lowering results and packed CFG preview

Baseline: R8 (`phase6-r8-numeric-ownership`). This source preview retains Go Stage 0, VM, the TJ self-hosted compiler and the independent C runtime/GC. No user-language ABI change or new runtime builtin is required. The Go backend already uses native Go records and numeric slices; it continues to compile and execute the same language and compiler-source tests.

## Changes

- Rewrite passes append integer operand IDs directly into graph-local storage and construct rows without transient `SIRVector` objects or duplicate append/copy sequences. Empty rows require no operand array. Cross-arena predecessor copies remain checked. Invalid operands continue to be represented by the verifier's invalid-ID sentinel.
- Lowering expressions carry a native integer encoding of `(type code, SSA ID + 1)`; zero is unsupported. Primitive codes have fixed meanings and other codes reference the current function's type arena. The encoding is bounded to signed 64-bit and the existing uint32 ID domain. This representation is private to lowering and never published across function arenas. Compound-assignment updates replace the encoded ID while retaining its type. `sirExpr` and its result constructor emit native `i64` returns in the bootstrapped compiler.
- Control-flow predecessor lists are now compressed adjacency offsets and packed numeric IDs; dominator children use packed links rather than per-block managed row objects. Iteration order, branch validation, dominance and phi membership checks are preserved. The numeric def/use index uses signed four-word rows; `sirBuildIndex` is the compatibility materializer.
- Numeric map-key widening copies the original AST child span and patches one edge, preserving immutable published ranges and avoiding a temporary child vector.
- Release the coordinator's reusable lowering-arena pool immediately after all waves join. Existing function-scoped slabs and worker-owned scratch remain GC-traced. This is not an independent GC per worker.
- `tests/native_r9_worker_policy.py` compares the unset default, 1/2/4/6 workers and `auto` on small, generated medium and frozen full compiler inputs. It rotates timing order, records actual traced admission/lane counts and RSS separately, checks identical IR per workload, and tests a 128 MiB memory budget. Fixed worker counts use a 2048 MiB admission budget; `auto` and unset use the existing default. Admission budgets are not hard RSS limits. Six requested workers may be capped by CPU affinity or policy. A local auto gate requires at least three trials, all three sizes, no median regression over 5% on any size, at least 10% speed improvement on the large input, and actual parallel participation. This gate is a decision aid; it does not automatically change compiler defaults. Serial remains default pending cross-platform qualification. Early collection and native aggregate ABI defaults remain unchanged.

## Qualification

`bash scripts/test/qualify-consolidated.sh fast --platform-format`

`bash scripts/test/test-r9.sh STAGE0 STAGE2 R8_COMPILER R8_SOURCE_TREE`

The R9-specific tests cover direct operand copies, snapshots, numeric index counts and signed locations, predecessor order, dominance, malformed phi and operand rejection, numeric expressions, managed references and compound assignments under full/generational GC. Existing differential tests remain in place.

## Open scope

A complete numeric AST/type representation, full elimination of managed lowering/verification scratch, independent worker-local allocation/reclamation, and reliable automatic worker selection across platforms are not asserted complete. Native integer result encoding is not equivalent to eliminating every boxed integer allocation. Performance targets must be assessed using same-input benchmark JSON, not historical results on a changing source tree. This is a development preview, not full nightly or interactive GUI qualification.



<a id="phase6-r8-numeric-ownership"></a>

# Phase 6 R8 — Numeric ownership development preview

Baseline: corrected R7 (`phase6-r7-worker-regions-specialization-fix`).

- Compiler target emission enables the guarded text writer fast paths by default. Audited immutable/fresh helpers do not emit global writer-gate calls. `TJ_COMPILER_FAST_WRITER=0` restores the legacy policy. Ordinary program defaults are unchanged.
- The self-hosted checker uses a dense symbol name vector and packed integer ID/type/depth/mutability columns, reusing slots at lexical scope exit. The Go checker continues to use native Go values and its existing lexical maps.
- AST edge construction and IR operand snapshots copy validated integer ranges directly into packed storage. Invalid bulk inputs do not partially append. The Go VM implements the same array-source operation; verifier fallback preserves invalid operand sentinels for negative tests.
- Virtual aggregate references are encoded as a kind and ID in one integer, with bounded dense lookup in the virtual executor. Managed aggregate object values and some other instruction/AST metadata are still present. This is not a complete numeric representation migration.
- Verifier use counts occupy a packed column; only the public legacy result map is materialized. Phi validation uses generation-stamped predecessor membership instead of repeated scans.
- Private idempotent reference writes can skip redundant publication and remembered-set work. New references still use the normal generational barrier, including old-to-young edges. Runtime ownership and tracing are not weakened.
- `TJ_COMPILER_R8_RETIRE_SLABS=1` with `TJ_COMPILER_R7_LANE_SLABS=1` retires the allocating slab reference at a function boundary. Live published values retain their normal GC roots and slab references. This is not an independent worker garbage collector. Physical slabs and the new retirement policy remain opt-in.
- Drop the unused AST owner-name map. Existing phase boundary reclamation remains optional. Keep serial compilation and existing native ABI defaults.

`bash scripts/test/test-r8-numeric.sh STAGE0 STAGE2` validates packed operands, VM parity, native GC modes, reused lexical slots, invalid scope rejection and ordinary-program writer-policy parity. The extended R7 worker matrix also tests unchanged private edges and retiring slab references. Full qualification: `bash scripts/test/qualify-consolidated.sh fast --platform-format`; `bash scripts/test/test-r8.sh STAGE0 STAGE2 R7_COMPILER R7_SOURCE_TREE`. Frozen-source comparisons explicitly disable fast writer output in both emitters so they measure the compiler executable, not a change in emitted code. The R8 compiler binary itself is built with its new defaults.

This development preview retains the Go stage 0 compiler, the self-hosted TJ compiler, the VM, independent C runtime and GC. Full independent worker heaps, complete numeric AST and IR arenas, allocation-free verification throughout, and a repeatable parallel speedup remain open qualification objectives.



<a id="phase6-r7-worker-regions"></a>

# Phase 6 R7 — worker regions and variable-width serialization

Development preview, derived from the qualified R6 source. Go Stage 0 and the independent native runtime/collector remain in tree. Serial compilation remains the default. Native aggregate ABI and early collection defaults are unchanged.

## Implementation

- Frozen signature parameter spans share one immutable packed word table. Builder-only maps and mutable operand storage are retired after registration on the serial registry construction path. The existing early-plan path retains its checked shared representation. When late specialization can append clone signatures, seal only the immutable signature-arena and object-schema subgraphs; leave the entries and name index writable.
- The poll-cycle verifier uses exact-sized packed indegree, marker and queue worklists. This removes boxed array growth; it does not claim that all verification is allocation-free.
- Fresh lowering lanes own their reusable instruction arena for a batch by default. Published scalar graphs remain traced; the old cross-wave pool is available with `TJ_COMPILER_PERSISTENT_ARENAS=1`.
- `TJ_COMPILER_R7_LANE_SLABS=1` permits bounded physical small-object allocation slabs for a worker lane. A fiber park or worker exit retires its allocator reference. Published/live objects pin their slab until collection. This is not an independently collected worker heap. `TJ_DISABLE_TLAB=1` overrides the policy. Off by default.
- Parallel compiler mutators use bounded, traced immutable integer and short-string caches. Shared serial caches remain frozen after worker admission; local cache entries use exact value/byte comparison. The stopped-world collector traces all registered mutator caches. `TJ_COMPILER_R7_LOCAL_CACHE=0` disables the new caches.
- The coordinator may enter a read-only lock-elision region after all task handles are joined and worker mutators retired. A spawn is rejected in this region. Writes and GC retain their normal synchronization. `TJ_COMPILER_R7_FINAL_READS=0` disables the read region.
- The direct SSA writer now supports arbitrary-width call, GEP and phi records, including phi predecessor rewriting, with checked native scratch and transactional failure semantics. Both compilers lower the formatter's offsets to native i64 values. `TJ_COMPILER_R7_VARIABLE_STREAM=0` restores the prior fallback, and `TJ_COMPILER_RAW_FORMAT_SPAN=0` freezes raw formatting ABI choices for comparison with earlier output.
- `TJ_COMPILER_R7_SEAL_REGISTRY=0` restores the unsealed registry representation. GC barrier wait profiling now includes participants that park behind an already-requested collection; barrier timing is not directly comparable with earlier instrumentation.

## Qualification

The standard Linux self-host bootstrap reproduced byte-for-byte LLVM IR and binaries. Focused worker/cache/slab tests cover 16 combinations of full/generational collection, fibers/pthread, and cache/slab ablation. Variable-width direct streaming tests validate exact call/GEP/phi bytes, long lines, malformed widths and offsets, and preservation of committed output. The frozen-source serial comparison emitted identical IR for all eight trials/profile runs. See the separately supplied reports for executed checks and their status.

MacOS workflow:

```sh
bash scripts/test/qualify-consolidated.sh fast --platform-format
bash scripts/test/test-r7.sh STAGE0 STAGE2 [R6_COMPILER R6_SOURCE_TREE]
```

The second command records example/fixture execution, worker determinism, runtime stress, frozen-source allocation and worker timings, lock profiling and cache/slab ablations. Timing trials are uninstrumented; lock profile totals are aggregate across threads and include profiling overhead. Worker requests and actual participation are distinct.

## Late specialization correction

A focused scoped-IR test found that a registry sealed before late call specialization rejects a legitimate clone-signature append. The corrected source freezes the original signature table but leaves the registry's appendable entries/name index writable if clone candidates exist. Seal the entire registry only when call specialization is disabled or its candidate set is empty. Initial-build timing and test evidence is kept separately from corrected-build evidence.

## Child-process fixture correction

The initial direct example sweep detected an intermittent `native_child_test.tj` failure. The library explicitly documents empty nonblocking reads as no bytes currently available, not EOF. Reading before observing exit could discard data written between those two calls. The fixture now observes the child status before reading and only terminates draining when that status already indicated exit and the subsequent read is empty. No API or child runtime behavior changed. The original/fixed stress comparison is retained separately.

## Remaining limits

This is not a complete numeric AST/IR representation rewrite or fully isolated region-based collector. Worker caches and slabs preserve the shared GC safety contract. Numeric signature and verifier worklists do not eliminate all temporary compiler allocations. Full parallel GC independence, allocation-free verification/indexing and comprehensive frontend retirement remain open. Do not change worker defaults solely on an instrumented result or a single speed trial. Qualification results apply only to the executed suite and platform.



<a id="phase6-r6-arena-streaming"></a>

# Phase 6 R6 development preview

Baseline: R5 compiler architecture. Retain the Go Stage 0 compiler and independent native runtime. Tor remains deferred. Serial compilation remains the default. Native aggregate ABI and early epoch collection defaults are unchanged.

## Implementation

- Compiler-only small inline reference/scalar vectors (1–32 initial array elements) and bytearray buffers (up to 64 initial bytes), with exact tail scanning, enclosing-object remembered sets, checked growth, scalar promotion and identity preservation. `TJ_COMPILER_R6_VECTORS=0` retains separate backing storage. Ordinary applications retain their existing allocation policy.
- Reuse the sealed runtime signature catalog and scope scratch; three-operand emission directly into numeric operand words; remove redundant retained name vector. Disable catalog/scope reuse with the existing `TJ_COMPILER_SIGNATURE_CATALOG=0` and `TJ_COMPILER_SCOPE_REUSE=0` ablations.
- Reuse per-lane fused lowering instruction arenas across joined waves by default, `TJ_COMPILER_PERSISTENT_ARENAS=0` ablation. Reuse the coordinator job vector; no unsafe unguarded mutation of published objects. Physical function-region slabs remain opt-in via `TJ_COMPILER_IR_ARENAS=1`.
- Fixed-format SSA lines write into the transactional IR file using a bounded stack buffer, with a temporary native buffer for longer lines. Variable-length and phi formatting retain the checked string path. `TJ_COMPILER_DIRECT_STREAM=0` retains buffered rendering; `TJ_COMPILER_STREAM_IR=0` retains whole-string output. The compiler-only native `compilerIRFormat` builtin is not a new public language feature or VM service.
- Release entire rendered plan graphs after final indexing/effects rather than constructing empty buffers for each retained plan. Existing frontend prune/seal and epoch policy remain unchanged.
- Private vector truncation uses the existing proven ownership fast path. Shared values retain their locks and write barriers.
- Adaptive dispatch learns a conservative per-lane reserve from increases in process peak RSS following joined waves. The existing admission ceiling, immediate shrink and two-wave recovery rules remain in force. `TJ_COMPILER_R6_WAVE_RESERVE=0` retains the former fixed 64 MiB reserve. This is an estimate, not a hard RSS limit.

## Qualification

Run `bash scripts/test/qualify-consolidated.sh fast --platform-format` on macOS, then `bash scripts/test/test-r6.sh STAGE0 STAGE2 R5_COMPILER R5_SOURCE_TREE`. Use an unchanged R5 source tree for the paired benchmark. All output flags are frozen in that benchmark. Full fixture, nightly, macOS and interactive qualification are separate from local focused tests. See separately packaged evidence for completed local checks and actual measurements.

## Outstanding architecture work

R6 is not full completion of priorities 1–8: complete numeric AST and IR conversion, physical worker-local arenas with explicit handoff, removal of shared heap/GC contention, fully numeric metadata, complete variable-width serialization and frontend lifetime management require more work. Parallel speedup is an acceptance criterion, not assumed from lower allocation volume.



<a id="phase6-r5-compiler-architecture"></a>

# Phase 6 R5: compiler representation and parallel scheduling (development revision)

Baseline: phase6-r4-compiler-memory. Go Stage 0 remains in-tree; the native runtime and GC remain independent. No Tor integration. No public language semantics or native aggregate ABI defaults changed.

## Implemented scope

- Numeric packed direct-index array-type metadata replaces the self-hosted map cache; reuse empty AST parameter vectors. Retire the frontend-only reverse type-name index at emission seal (`TJ_COMPILER_KEEP_FRONTEND_INDEX=1` retains it for diagnostics). Full AST/IR arena conversion and comprehensive lifetime management remain open.
- Fixed compiler structs with compact storage and nonzero arity fuse the managed object and mutable pointer tail into one allocation. Precise tracing recognizes the inline tail and barriers remember the base object. Conservative tracing, scalar sidecars, independent field values, shared publication and legacy fallback are preserved. `TJ_COMPILER_R5_INLINE=0` selects legacy field storage. This does not fuse variable-sized or other object representations.
- Compiler integer and short-text cache capacity is expanded, dense values prewarmed before parallel admission; checked formatter operands are reused and short output is copied through the cache. `TJ_COMPILER_R5_FAST=0` ablates the R5 fast paths and restores effective cache sizes. Ordinary application mode retains its existing policy.
- Proven private compiler object reads/writes avoid redundant guarded wrapper entry/exit when trace mode is off. Published/shared objects keep synchronization. Go canonical target tape reuses operand scratch. Complete direct serialization and integer unboxing remain open.
- Self-host lowering/render scheduling skips already-ready jobs, pre-populates their ordered results, uses packed lane order, bypasses empty plan passes and bounds useful render concurrency by pending work. Runtime returns the actual admitted dispatch width, not requested width, where dynamic adjustment is unavailable. Existing memory budget policy remains intact; serial default unchanged.

## Linux evidence

Frozen R4 input, single worker, full GC, raw index and formatter output flags off: 3,865,905 -> 2,961,280 allocations, 375,727,951 -> 357,473,585 cumulative payload bytes, median 6.817498 -> 6.760547 seconds, median RSS 167,153,664 -> 143,593,472 bytes. All eight emissions match SHA-256 c112a5708fa92a7ada8d21a43b72ae491fed967cc507ca90bf0ad2d59b2fb7ae. Noncached integer requests 371,380 -> 254,627; separate fixed struct value storage 614,660 -> 0. The serial timing difference is small. One timed trial per revision at two and four workers plus four separately traced runs confirms output parity and real parallel work, not a speedup. Two/four workers remain slower than the serial benchmark on this Linux host. Do not infer macOS timings from Linux.

Standard bootstrap IR matched; initial binaries linked against different runtime revisions during development, then matched exactly after both were linked against the final runtime. Go tests, 20 inline-storage cases (including 4 real-worker cases), 8 schema cache configurations, inline ASan/UBSan (2 modes, leak checks disabled), raw formatter/index (16 each), critical execution (24), native reference/mutable ABI (32), and 36 small-corpus worker/collector IR emissions with 12 execution checks passed. A test initially returned a struct from a callback that requires an integer; corrected the test to return an integer and verify shared mutation separately. Stage 0 does not advertise the self-host worker trace; test now enforces this trace only for the self-host compiler, while still executing Stage 0 comparisons. See accompanying reports for additional tests and limitations. Full consolidated, complete fixture/nightly and macOS qualification remain separate.

## Qualification

Run `bash scripts/test/qualify-consolidated.sh fast --platform-format`, followed by `bash scripts/test/test-r5.sh STAGE0 STAGE2 R4_COMPILER R4_SOURCE_TREE` with absolute paths. Preserve R4 for the frozen-source comparison. Runner includes complete example/fixture sweeps, inline fields, deterministic worker matrix, packed and target ablations, blocking-I/O stress (1000 executions), allocation and parallel benchmarks and memory-policy diagnostics. No retries or timeout inflation. Source manifest is verified before platform formatting.

## Remaining targets

Under 2.5 million requests, under 275 MiB cumulative payload, under 100,000 noncached integer allocations remain unmet. The macOS speed and RSS goals require measurement. Priorities 1–8 are advanced, not all completed: comprehensive numeric arena conversion, lifetime-aware release, direct serialization, and profitable parallel lowering remain outstanding. Default early collection and native aggregate ABI enablement are deferred.



<a id="phase6-r4-compiler-memory"></a>

# Phase 6 R4: compiler memory and allocation optimization (development revision)

Baseline: phase6-r3-blocking-pool-fix. The Go bootstrap compiler remains maintained in-tree; TJ retains its independent native runtime and collector. No Tor integration changes.

## Changes

- Compiler-only bounded, GC-traced schema cache for immutable fixed-struct field names; exact type, arity and name matching, independent mutable value storage, serial publication and read-only lookup during parallel work. Compiler short-string cache and concatenation/join identity paths avoid redundant buffers. Disable the new cache with `TJ_COMPILER_R4_CACHE=0`; the existing compiler value-cache disable switch also applies.
- Self-host AST stores share immutable empty vectors; edge compaction bulk-copies packed spans. Go retained call reverse-edge indexing uses numeric generation stamps; signature equality uses exact slice comparison. Scratch maps and SSA rendering scratch are reused; consumed Go metadata references are dropped. These changes do not replace all AST and IR objects with arenas.
- Both compilers support the internal raw `tj_compiler_format_span_raw` ABI with i64 offset and length, backed by the same checked formatting implementation as the boxed interface. `TJ_COMPILER_RAW_FORMAT_SPAN=0` selects boxed output for ablation. Ordinary application policy remains unchanged.
- Existing phase-boundary collection (`TJ_COMPILER_EPOCH_COLLECT=1`) remains optional; R4 adds a reproducible memory-policy diagnostic. No global GC default change. Earlier release of frontend data is partial, not a complete lifetime/arena redesign.
- Retain the R3 blocking-pool fix; the diagnostic now checks all fixture markers and preserves every execution result. No retries or timeout inflation.

## Linux evidence

Final paired benchmark on frozen R3 source, single-worker full-GC compiler emission, raw reference/format output switches off for identical cross-revision output: 5,132,413 -> 3,863,316 allocation requests; 445,332,163 -> 375,458,724 allocated payload bytes; median emission 7.901 -> 6.785 s; median peak RSS 250.45 -> 159.21 MiB. All eight emissions have identical SHA-256. Noncached integer allocation requests 456,859 -> 371,152. This is a workload-specific benchmark, not a general performance guarantee.

Standard self-host bootstrap reproduces exact LLVM IR and binary. Go tests, runtime formatting, cache matrix (8 cases), cache ASan/UBSan (2 GC modes, leak detection disabled), raw formatter (16), raw reference index (16), critical execution (24), reference/mutable ABI, packed compiler tests, 12 selected examples on both compilers and 200 blocking-I/O diagnostic executions passed. The full Linux consolidated and example/fixture sweeps and all macOS qualification remain separate; do not infer coverage from the focused tests. See the accompanying Linux reports for exact status, including any further checks completed after this note.

## Qualification

Run `bash scripts/test/qualify-consolidated.sh fast --platform-format`, then `bash scripts/test/test-r4.sh STAGE0 STAGE2 R3_COMPILER R3_SOURCE_TREE` with absolute paths. The latter includes complete example execution and fixtures, packed and target ablation, blocking-I/O stress (1000 runs), frozen-source allocation and optional early-reclamation diagnostics. Source manifest verifies shipped files before platform-specific formatting. Preserve the corrected R3 installation as benchmark input.

## Open work

Full numeric metadata arenas, early frontend reclamation, complete virtual-value unboxing and allocation-free verification/rendering remain incomplete. Linux benchmark reaches fewer than four million allocation requests, but does not reach 350 MiB allocated payload or fewer than 200,000 noncached integer boxes. macOS speed and peak-RSS targets require measurements on that platform. Parallel lowering and default native ABI enablement are later priorities.



<a id="phase6-r3-blocking-pool-fix"></a>

# R3 blocking-worker demand correction (development preview)

macOS R2/R3 diagnostic: 398/400 passed. Both failures were Stage 0 native executables using four-worker fibers. The .started and .release files existed; the binary fixture file did not. This predates R3; the exact cause of the macOS failure is not confirmed.

The old blocking-pool growth predicate considered idle workers but not jobs already queued for those workers. A worker signaled for the first job could still be counted idle at submission of a dependent job. The new predicate tracks queued and active jobs under the existing mutex, growing up to the configured limit when demand exceeds available capacity. The existing FIFO queue, job completion ordering, runtime locking and collector protocol are retained. No timeout increases or retry masking.

The deterministic C regression warms a single worker, enqueues a dependent pair while holding the pool mutex, requires a second worker before dequeue, and verifies both jobs complete and the pool drains. It is integrated into the coordination harness. Linux: unit passed; 200/200 native fixture executions passed with rebuilt Stage 0 and existing R3 self-hosted frontend using the revised runtime. Broader coordination rerun incomplete during forced migration; no full bootstrap or macOS qualification of this patch asserted. R3 peak RSS regression unchanged/unmeasured by this patch.



<a id="phase6-r3-integer-unboxing"></a>

# Phase 6 R3 — raw reference indexing and allocation preview

Development baseline: corrected R2. Both the Go bootstrap and TJ self-hosted compiler remain supported. The independent native runtime and GC are unchanged in architecture.

## Implementation

- `tj_array_index_ref_raw` and `tj_array_set_ref_raw` receive raw i64 indices rather than allocated integer objects for supported reference arrays. Runtime array checks, synchronization, barriers, bounds errors and sealed-array checks remain in place. The optimization is default for compiler-internal builds and opt-in for other programs with `TJ_COMPILER_RAW_REF_INDEX=1`. Set it to `0` for the previous lowering path; raw scalar array ablation also disables this path.
- The Go and TJ IR signature arenas share immutable parameter spans using a trie of numeric type identities. Structural type interning from R2 remains intact. This is incremental, not whole-compiler structural type compaction.
- Virtual-object execution reuses temporary operand storage, copying values that must survive reuse. This is not a fully unboxed virtual execution engine.
- Verifier phi predecessor validation uses generation-stamped numeric tables, and operand traversal avoids redundant lookups. All existing semantic checks remain required.
- The retained target renderer reuses temporary call argument storage. This is not a complete streaming SSA renderer.
- The integer call profiler instruments a disposable compiler's LLVM calls and distinguishes direct cache hits/misses. It is serial-only and cannot attribute indirect runtime boxing. Do not compare instrumented wall time with production timings.

## Reproduce

```
bash scripts/test/qualify-consolidated.sh fast --platform-format
bash scripts/test/test-r3.sh STAGE0 STAGE2 R2_COMPILER R2_SOURCE_TREE
```

Optional diagnostic (use LLVM IR of the compiler being measured):

```
python3 bench/native_integer_box_profile.py COMPILER.ll --runtime-tree COMPILER_SOURCE_TREE --source-tree FROZEN_R2_SOURCE_TREE --report-json verification/box-profile.json
```

The R3 comparative benchmark explicitly disables raw reference-index *emission* so that R2 and R3 emit identical IR from a frozen R2 source. The optimized candidate executable still uses the new raw indexing operations internally. It records allocation counts, cumulative requested bytes and OS-reported peak RSS. The comparison is a correctness/measurement gate, not an automatic speed or memory threshold gate.

## Measured limitations

The paired Linux benchmark recorded 6,387,091 -> 5,123,946 managed allocation requests, 515,435,117 -> 444,662,519 requested bytes, 1,681,612 -> 456,163 noncached integer allocation requests, and median emission 8.320 -> 8.026 s. All eight emission hashes matched. Median peak RSS increased 245,284,864 -> 263,032,832 bytes; peak-memory reduction is not achieved. Type and verifier compaction, virtual-value unboxing and streaming serialization remain incremental. The macOS comparative measurements and full nightly/manual GUI release qualification are separate gates. The experimental aggregate ABI remains opt-in.



<a id="phase6-r2-packed-allocation"></a>

# Phase 6 R2 — packed allocation development preview

Baseline: manifest-corrected Phase 6 CFG Allocation R1. Stage 0 Go compiler stays in-tree. No public language, runtime ABI or GC dependency changes are introduced.

## Changes

- Self-hosted signature records are reused across constant clones and native clone registration. The Go signature arena reserves a capped span directly, removing a temporary numeric slice, and the verifier reads parameters without constructing a slice.
- Packed numeric work queues and clone remapping replace temporary integer arrays. Constant cloning builds remapped operands directly into the destination graph; columnar emission bulk-copies independently verified spans. Instruction ID and opcode reads are reused in verifier indexing.
- Fused verifier preflight validates all row handles and both operand spans and counts definitions before other graph traversal. Dominance, type, GC ownership, poll and root checks remain independent. Four additional malformed-record tests exercise both full and fast verification.
- Fixed-width retained target records append fields directly to the operand tape instead of allocating an array for every instruction. Variable-width phi and call data retain their established representation. The target verifier and serializer remain in place.
- Both compilers preflight native mutable aggregate alias conflicts. If arguments alias a private virtual object, the existing bounded virtual interpreter may preserve identity without materializing it; unsafe native calls remain forbidden. Failure of that interpreter still discards the speculative rewrite. The regression requires no native alias call, no unnecessary object construction, correct results and GC stress safety.

## Verification and limits

Run the consolidated fast gate on a clean source tree, followed by `scripts/test/test-r2.sh STAGE0 STAGE2 [R1_COMPILER R1_SOURCE_TREE]`. The optional baseline requires a generated R1 compiler_driver.tj and a matching R1 binary. The comparison measures paired wall time separately from allocation profiling. Full production qualification, interactive platform testing, and the nightly release gate are separate. The entire compiler is not yet allocation-free; the optimization remains incremental. No feature flags were default-enabled.



<a id="historical-release-history"></a>

# Development: Phase 6 preparation

- Freeze the qualified Phase B final closeout source and native seeds before modifying the compiler.
- Add bounded safe YAML loading and block/flow dumping, and native web MVT layouts/partials.
- Make native retained backend gates unconditional; Go keeps its reference-only diagnostic path.
- Replace runtime allocator remapping with explicit heap/libc ownership and lint.
- Use named native opcodes and numeric read lowering; independently audit physical root layout.
- Replace retired compatibility ablations with strict executions; add parallel arena/epoch/IR-region units and TSan qualification.
- Consolidate historical compiler documents into [COMPILER_CHANGELOG.md](CHANGELOG.md#compiler-history).

This is a development revision, not a release certificate or full YAML 1.2 conformance claim.

# Changelog

## 2026-11-23 — BitTorrent peer-wire and connection manager

- Added native TJ peer-wire frame reading and decoding for keep-alive, choke/unchoke, interest, have, bitfield, request, piece, cancel, port, fast-extension, and extended messages.
- Added synchronous TCP peer connection management with handshake validation, incremental reads for fragmented TCP streams, peer state updates, close handling, and send helpers for protocol messages.
- Added extension/fast-extension capability checks from handshake reserved bits.
- Added Stage 0 and rebuilt Stage 2 codec tests plus a local mock TCP peer integration test that fragments handshakes and peer-wire frames.
- Verified with `sh scripts/test/test-bittorrent-network.sh`; no public trackers, DHT nodes, or swarms are contacted.

## v2.9.6-dev — conformance and interactive signup example

- Added `input(prompt)` and `toLower(string)` to both Stage 0 and Stage 2, with matching native runtime support.
- Added `examples/signup_validator.tj`, a TJ translation of the supplied Python signup validator, preserving its prompts, validation report, retry loop, and username suggestion.
- Matched Stage 2 initializer-type diagnostics to Stage 0 wording and source positions; added a byte-for-byte regression assertion for this diagnostic.
- Added deterministic Stage 0/Stage 2 differential tests over 24 generated arithmetic programs plus invalid syntax/type/call/return cases.
- Expanded bootstrap checks for interactive input and the translated signup program; isolated test scratch files to unique temporary directories.
- Updated self-hosting status and test documentation to distinguish verified behavior from remaining platform and diagnostic-coverage limits.

## v2.9.5-dev — Stage 2 command-line compatibility

- Expanded the TJ-written driver to support `run`, `check`, `tokens`, `emit-ir`, and `build`, including `-o` output paths and Stage 0-style default output names.
- Preserved the original `input.tj [output]` invocation used by the bootstrap pipeline.
- Added the `exit(int)` runtime primitive to both compiler backends so Stage 2 propagates compile failures and child-program exit statuses.
- Added `selfhost/cli_test.sh` and wired it into the bootstrap to test command coverage, generated output, modules, diagnostics, usage exit codes, and non-zero program exit statuses.
- Documented remaining strict-parity gaps: `TJ_PATH` and directory module entry points, runtime path resolution outside the repository root, and byte-for-byte token/diagnostic output parity.

## v2.5.0 — LLVM native compiler transition

- Added direct checked-AST to LLVM IR lowering.
- Added native `build` and `run` paths that invoke clang and link the embedded TJ C runtime.
- Added `emit-ir` for inspecting generated LLVM IR.
- Native backend covers functions/recursion, scalar operations, conditionals, loops, arrays, maps, structs, indexing, fields, and built-ins.
- Kept the previous bytecode/VM implementation temporarily for compatibility tests and benchmark history; the CLI no longer uses it.
- Documented that the compiler is still Go-seeded and not yet self-hosted. Added an explicit two-stage bootstrap plan.

## v2.6.0-dev — TJ self-hosting front-end work

- Added TJ-written lexer, AST parser, and initial static checker under `selfhost/`.
- Added native runtime helpers for string scanning, splitting, conversion, and dynamic array append.
- Added LLVM native-runtime regression coverage and self-hosted front-end smoke tests.
- Documented the remaining LLVM-backend-in-TJ and stage-0/stage-1/stage-2 bootstrap work explicitly; this snapshot is not yet self-hosting.


## v2.7.0-dev — TJ AST/checker parity and LLVM emitter port

- Expanded the TJ parser to cover map literals and nested map/slice type syntax, imports, typed and empty arrays, uninitialized typed `var` declarations, if/elif/else, for loops, and break/continue nodes.
- Completed the TJ checker for the stage-0 AST surface: struct declarations/literals/fields, map and array typing, map key/value validation, function signatures and built-ins, lexical scope/shadowing, assignment targets, and loop-flow validation.
- Added a TJ-written LLVM IR generator (`selfhost/llvmgen.tj`) covering every expression and statement node in the stage-0 AST, including short-circuit boolean control flow and runtime calls for arrays, maps, structs, strings, and mutation.
- Added stage-0 Go checker parity improvements for nested map/slice type parsing, map key validation, aggregate assignment validation, and `push`/uppercase built-in checking.
- Added self-hosted checker and LLVM emitter smoke programs. The test suite compiles the emitted TJ-generated LLVM IR with clang and executes the native result.
- This does not yet complete self-hosting: source file I/O, the native compiler driver, and stage-0 → stage-1 → stage-2 bootstrap remain outstanding.

## v2.7.1-dev — example/runtime output fixes

- Replaced the native runtime's `<object>` placeholder formatting with recursive, readable formatting for arrays, maps, and structs; nested strings are escaped and quoted.
- Fixed map storage reallocation sizing when inserting new keys.
- Updated the shipped collection and struct examples to exercise aggregate printing directly.
- Strengthened `test.sh` to assert the exact output of every shipped example, including the hello greeting, aggregate values, and struct formatting.
- Added a native compiler regression test for nested aggregate formatting and documented the platform-specific Linux binary/build-from-source instructions.


## v2.7.2-dev — portable native runtime ABI

- Fixed native runtime calls for printing and aggregate construction to use explicit pointer-array arguments instead of C variadic arguments. This avoids target-specific variadic calling-convention mismatches that could corrupt values on macOS/Apple Silicon.
- Kept the legacy variadic entry points for the TJ-written LLVM emitter until its runtime ABI is migrated; the stage-0 Go LLVM backend now calls the fixed-ABI entry points.
- Added a regression assertion that generated LLVM IR uses the fixed-argument print ABI.

## v2.8.0-dev — module loading and language-level errors

- Added recursive `.tj` import loading, relative module resolution, `TJ_PATH` search roots, directory module entry points, dependency-order merging, load-once semantics, and cycle diagnostics.
- Added `throw` and lexical `try`/`catch` statements, native runtime error storage/propagation across function calls, catch-value binding, and non-zero reporting for uncaught errors.
- Added module and exception examples plus native execution regressions.
- Class declarations, methods, constructors, visibility enforcement, and inheritance remain future work; existing structs continue to provide field-bearing object values.


## v2.9.0-dev — classes, objects, and inheritance

- Added class declarations with typed fields and instance methods requiring an explicit first `self` parameter.
- Added `init` constructor invocation through `ClassName(arguments)`.
- Added public/private/protected member access checks.
- Added single inheritance with inherited fields, constructors, methods, and child overrides.
- Preserved existing struct declarations/literals and their runtime representation.
- Added native class/inheritance/visibility regression tests and a runnable class example.
- Updated TJ-written lexer/parser/checker to recognize class syntax and check basic constructors/method calls. The TJ-written LLVM generator does not yet lower class nodes; full self-hosted backend parity remains outstanding.

## v2.9.1-dev — native driver runtime primitives

- Added native `readFile` and `writeFile` built-ins with TJ error propagation.
- Added `args()` and zero-based `arg(index)` access to process arguments.
- Added `runProcess(program, []string)` using fork/execvp/waitpid and an explicit argv vector; no shell is invoked.
- Passed argc/argv into the generated native entry point and added runtime API tests covering file I/O, argument access, and process exit status.
- These are runtime primitives for the future TJ compiler driver; the self-hosted driver and two-stage bootstrap remain separate work.


## v2.9.2-dev — TJ-written compiler driver

- Added `selfhost/driver.tj`, a TJ command-line driver that reads source with `readFile`, tokenizes with the TJ lexer, parses the AST, runs the TJ checker, emits LLVM with `emitLLVM`, writes `.ll`, and invokes clang through `runProcess`.
- Added `selfhost/compiler_driver.tj` generation to `selfhost/build.sh`; it concatenates the canonical lexer, parser, checker, LLVM generator, and driver without the component smoke-test entry points.
- Extended the TJ checker and TJ LLVM generator with native file, argv, and process built-ins, and passed argc/argv into generated native entry points.
- Added end-to-end tests that build the TJ driver with stage 0, use that executable to compile and run a TJ program, and verify that a type error is caught before clang.
- This creates a stage-0-built TJ driver, not a completed stage-2 bootstrap. Self-hosted class lowering, import/module resolution, and fully matching diagnostics remain incomplete.


## v2.9.3-dev — self-hosted class/module lowering and stage 1

- Added TJ LLVM lowering for class construction, inherited instance fields, constructors, instance methods, inherited method lookup, and method overrides using the existing struct-compatible runtime representation.
- Extended the TJ checker to resolve inherited class fields.
- Added dependency-first import loading to the TJ driver, resolving quoted `.tj` modules relative to the importing source and loading each path once.
- Built `tjc-stage1` from `selfhost/compiler_driver.tj` using the Go stage-0 compiler. Verified that stage 1 compiles and runs the class/inheritance and module examples.
- Stage 1 did not complete compiling its own full compiler source in this environment (the process was terminated under memory pressure); stage 2 and bootstrap equivalence are not claimed.

## v2.9.4-dev — bounded-memory LLVM text assembly and stage 2

- Replaced the TJ LLVM generator's repeated whole-string concatenation with chunk accumulation for instruction lines and globals.
- Added native `joinStrings([]string, string)` implemented with a growable C string buffer, making final IR assembly linear-time rather than quadratic.
- Added type-checking and LLVM lowering for `joinStrings` in both the Go and TJ compiler paths, plus a native regression test.
- Reduced stage-1 self-compilation peak RSS from approximately 3.71 GB (killed by the environment) to approximately 321 MB.
- Successfully built stage 2 with stage 1, then compiled the compiler again with stage 2. The stage-2 and stage-2-rebuilt executables are byte-identical.
- Verified stage 2 compiles and runs the class/inheritance, module, and hello examples.

## Stage-2 compatibility follow-up

- Added Stage-2 module lookup through `TJ_PATH`, including `.tj` suffix inference and directory entry points `mod.tj` and `index.tj`.
- Added executable-relative runtime discovery (`<compiler-dir>/runtime/tj_runtime.c`) and the `TJ_RUNTIME` override, so the compiler no longer requires the repository root as its current working directory.
- Matched Stage-0 token column/quoting/padding output and sent usage/errors to stderr.
- Added runtime helpers for environment lookup, executable path discovery, file existence, stderr diagnostics, and Stage-0-compatible token formatting.
- Extended Stage-2 CLI tests for module lookup, external working directories, token-output parity, and diagnostic streams.

## Self-hosting conformance and module diagnostics

- Stage 2 now distinguishes modules currently being traversed from modules
  fully loaded, canonicalizes import paths, and reports complete circular-import
  chains without rejecting valid shared dependencies in diamond graphs.
- Added TJ `try`/`catch` and `throw` parsing, checking, and LLVM lowering so the
  shipped exception example runs on Stage 2 as well as Stage 0.
- Sorted struct-literal fields during Stage 2 LLVM generation to match Stage 0
  object formatting and runtime output.
- Expanded the bootstrap CLI suite into a Stage 0/Stage 2 differential suite
  covering all shipped runnable examples, token streams, check behavior,
  runtime stdout/stderr and exit statuses, module cycles, diamond imports,
  invalid syntax/types, and uncaught exceptions.

## Native backend optimization pass

- Added compile-time folding for side-effect-free integer, floating-point, and boolean unary/binary expressions.
- Switched native code generation to Clang `-O3` and section-level function/data emission.
- Split LLVM program objects and runtime objects into content-addressed caches (`TJ_CACHE_DIR` overrides the default cache location).
- Linked with dead-section elimination (`--gc-sections` on ELF, `-dead_strip` on macOS) so unreferenced runtime helpers can be discarded.

## Typed LLVM primitive lowering

- Added an unboxed LLVM representation for explicitly typed `int`/`int64`, `float`/`float64`, and `bool` function parameters and eligible local variables in the Stage 0 native backend.
- Lowered primitive arithmetic, comparisons, and boolean operators to native LLVM instructions; boxed/unboxed only at dynamic runtime boundaries.
- Added runtime conversion helpers for boxed values assigned to typed locals or passed to typed parameters.
- Added native execution and LLVM-IR regression tests for integer loops, typed parameters, floating-point arithmetic, and booleans.
- Initially kept Stage 0 -> Stage 1 bootstrap compatible with `TJ_DISABLE_NATIVE_TYPES=1`; this temporary workaround was removed once Stage 2 gained matching typed primitive lowering.


## Stage-2 typed LLVM representation

- Brought primitive LLVM lowering into the TJ-written Stage-2 backend for `int`/`int64`, `float`/`float64`, and `bool` values.
- Added typed LLVM function parameters and return values, with matching call-site signatures and boxing/unboxing only when crossing into dynamic runtime operations.
- Added inference for eligible primitive locals from literals, native arithmetic/comparisons, and known primitive-returning calls; native compound assignments and zero-initialized typed locals use native slots.
- Preserved short-circuit evaluation by routing `&&` and `||` through the existing control-flow lowering rather than eager LLVM boolean operators.
- Removed the bootstrap workaround that disabled Stage-0 native types while producing Stage 1; the complete Stage 0 -> Stage 1 -> Stage 2 -> rebuilt Stage 2 chain now passes with typed lowering enabled.
- Added Stage-2 IR and runtime tests for typed integer/float/bool signatures, inferred locals, and primitive return values.
- Class methods, aggregate values, and dynamic values retain the boxed pointer ABI for now.

## Typed ABI completion and native benchmark

- Extended Stage 0 to emit native LLVM return types for primitive-returning functions and class methods, including correctly typed direct call sites.
- Added primitive parameter and return lowering for class methods in both Stage 0 and the self-hosted Stage-2 LLVM generator. Constructors pass typed initializer arguments using the method's declared parameter types.
- Added Stage-0 inference for immutable primitive locals initialized from literals, native expressions, or known primitive-returning calls. Mutable locals are inferred only when explicitly annotated, avoiding unsafe representation changes after reassignment.
- Added direct native lowering for compound assignments (`+=`, `-=`, `*=`, `/=`, `%=` and increment/decrement) on typed local slots.
- Fixed boolean `or` lowering so it emits `or i1` rather than being mistaken for a floating-point comparison.
- Added a Stage-2 bootstrap regression for a class with a typed initializer parameter, typed method parameter, and primitive return value.
- Added `bench/native_types.sh`, which compares identical optimized native workloads with typed lowering enabled and disabled, validates output equivalence, and reports binary size and median runtime.
- Aggregate objects (structs, classes, arrays, and maps) continue to be heap references passed as LLVM `ptr`; their fields/elements are still stored as dynamic tagged runtime values (`V*`). Fully unboxed aggregate layouts require typed aggregate declarations and corresponding runtime/layout changes, so this release does not claim to eliminate that representation cost.
- Added typed field/index read intrinsics for statically typed primitive fields and homogeneous primitive arrays/maps. Struct/class field types and array/map element types flow from declarations or literals into Stage 0 and Stage 2; LLVM receives native `i64`, `double`, or `i1` results without an intermediate boxed return value.

## BitTorrent tracker, DHT, and piece-selection foundation

- Added `udpExchangeHex(host, port, payloadHex, timeoutMs)` to the Stage-0 VM/type checker/LLVM runtime and the self-hosted Stage-2 checker/LLVM generator/runtime ABI.
- Added TJ-side HTTP tracker announces for plain HTTP endpoints, including byte-wise percent encoding of the 20-byte info hash and peer ID.
- Added BEP 15 UDP tracker connect/announce support.
- Added magnet v1 `btih` parsing for hexadecimal and Base32 hashes, including display-name and tracker extraction.
- Added BEP 5 DHT ping, `get_peers`, token-based `announce_peer`, and compact IPv4 peer extraction.
- Added compact peer address helpers, BEP 3 MSB-first bitfield parsing, bitfield message extraction, and rarest-first piece selection.
- Added local mock HTTP/UDP tracker and DHT integration tests that build and exercise both Stage 0 and Stage 2 compilers.
- HTTPS tracker support, iterative DHT routing/bootstrap, BEP 9 metadata exchange, IPv6 compact peers, complete peer-wire state management, block downloading, piece verification, and seeding remain future work.


## Native TJ BitTorrent block download engine

- Added `lib/bt_download.tj` with per-block request tracking, per-peer request windows, caller-driven scheduling across multiple connected peers, request expiry/cancel, and unsolicited/duplicate block rejection.
- Added block assembly for 16 KiB BEP 3 blocks, final short-block handling, complete-piece SHA-1 verification against torrent metadata, corrupt-piece discard, and ordered binary-safe output writes.
- Added progress reporting and completion state. Out-of-order verified pieces are buffered until preceding pieces are ready to flush.
- Added Stage 0 and rebuilt Stage 2 unit tests plus a two-peer local TCP integration test that verifies distinct requests, piece responses, SHA-1 validation, and final file assembly.
- Current scope: single-file BitTorrent v1, synchronous caller-driven peer polling; multi-file layout, resume, optimized random-access writes, automatic timers/event loop, and seeding remain future work.


## BitTorrent multi-file, resume, and cooperative peer event loop

- Extended v1 torrent metadata parsing to decode ordered multi-file paths, lengths, and global offsets; rejects unsafe path components.
- Extended the block engine to map verified global pieces into nested multi-file output paths, create directories, and write each file after all overlapping pieces verify.
- Added persistent resume state (`.tjresume`) with info-hash matching and per-piece SHA-1 revalidation before restoring progress.
- Added `tcpPollReadable` to Stage 0 VM/type checker/LLVM and self-hosted Stage 2 checker/LLVM/runtime ABI, plus `makeDirs` for safe output directory creation.
- Added `lib/bt_async.tj` cooperative non-blocking peer event loop with incremental TCP buffering, complete-frame decoding, and peer-state updates.
- Added multi-file/resume tests and local asynchronous peer integration tests for Stage 0 and rebuilt Stage 2.
- Event-loop scheduling remains cooperative: the application drives ticks, request deadlines, and reconnect policy; no background thread pool is included.


## Native BitTorrent CLI downloader

- Added `lib/bt_client.tj` and `examples/tj-torrent.tj` to connect tracker discovery, peer handshakes, the asynchronous peer event loop, block scheduling, SHA-1 verification, multi-file output, and resume into an executable `download` command.
- Added local end-to-end CLI integration tests that run against a mock HTTP tracker and mock TCP peer under both stage0 and rebuilt stage2.
- Initial coordinator intentionally uses one connected peer at a time and supports v1 `.torrent` files with primary HTTP/UDP tracker announces and compact IPv4 peer records.

- Added announce-list tracker fallback, a BEP 5 DHT bootstrap get_peers attempt
  when tracker discovery is empty, and BEP 7 compact IPv6 peer parsing for
  HTTP tracker peers6 responses.


## BitTorrent peer-discovery and connection improvements

- Corrected peer statistics: discovered, attempted, and successfully connected peers are reported separately.
- Added `tcpConnectTimeout(host, port, timeoutMs)` to the TJ runtime and used a configurable 5000 ms peer connection timeout in the downloader.
- Tracker discovery now visits every URL in the BEP 12 announce-list and merges unique compact IPv4/IPv6 records up to the configured peer limit instead of stopping after the first tracker with results.
- Added bounded iterative BEP 5 DHT `get_peers` lookup: bootstrap routers are queried, returned compact nodes are queued, and subsequent nodes are queried for peer values.
- DHT lookup is attempted after tracker-discovered peers fail to connect, avoiding unnecessary DHT delays when a tracker peer is already reachable.
- Tracker announces are refreshed every 1200 download ticks (approximately one minute with the current 50 ms event-loop tick), merging newly returned peers into the discovery set.
- The command-line downloader continues to manage one active peer connection at a time; it tries discovered peers sequentially. Parallel multi-peer session management remains separate work.
- Exposed the peer TCP connect timeout and peer discovery cap as optional CLI arguments; defaults are 5000 ms and 32 peers.


## BitTorrent multi-peer coordinator and peer-data validation

- Reworked the CLI coordinator to keep multiple peer TCP sessions open up to the configured peer cap, poll each session cooperatively, and schedule independent block request windows by peer index.
- Added a two-peer end-to-end CLI fixture; both Stage 0 and Stage 2 now establish two peer handshakes and complete a SHA-1-verified download.
- Fixed a DHT traversal indexing error that skipped every peer discovered by DHT after merging the tracker list. DHT peers are now appended after tracker peers and attempted.
- Filtered unusable compact IPv4 addresses (unspecified, multicast/reserved and documentation ranges) while retaining private/LAN addresses for local swarms.
- Corrected BEP 15 UDP announce response statistics offsets and added checks for interval, incomplete and complete counts.
- Tracker refresh now merges newly discovered IPv4 peers and attempts new connections while the download loop is active.
- Targeted Stage 0 and Stage 2 tests pass for peer protocol, two-peer CLI handshakes/download, tracker HTTP/UDP, DHT primitives, block engine, multi-file/resume, and asynchronous peer events. The combined full test script exceeded the execution timeout during its CLI integration section; it is not marked as a full-suite pass.

## Persistent BitTorrent peer sessions

- Added persistent peer-session create/restore/store/step/close helpers.
- Preserve partial TCP frames, queued peer-wire messages, choke/interest state,
  bitfields, and keepalive counters across event-loop ticks.
- Added periodic peer keepalives and disconnect handling for poll/read/send
  failures.
- Updated the downloader coordinator to restore and store full session state,
  service active peers, close failed sockets, and count only live sessions.
- Added Stage 0 and Stage 2 mock-peer integration coverage for session restore
  and keepalive delivery.


## 2026-11-23 — BitTorrent scheduling and recovery optimization

- Added availability-indexed rarest-first piece selection with rotating tie breaks and availability cleanup when peers disconnect.
- Added endgame mode with cross-peer duplicate block requests, first-response-wins behavior, and queued cancel messages for losing requests.
- Added per-peer good/bad block and bad-piece attribution counters; hash failures penalize contributing peers without penalizing peers that only had outstanding requests.
- Added throughput-sampled adaptive request windows (bounded from 2 to 16 outstanding requests per peer) and scheduler diagnostics.
- Replaced single resume snapshots with alternating generation-numbered, SHA-1-checksummed `.tjresume.a` / `.tjresume.b` slots, preserving `TJBTRESUME1` read compatibility and fallback to the previous valid slot after a torn latest write.
- Added `examples/bt_advanced_scheduling_test.tj` for rarest-first, endgame duplicate cancellation, reputation, adaptive windows, and resume-slot recovery.



<a id="compiler-history"></a>

# Compiler historical changelog

Historical preview notes are retained here for provenance. They are not current release claims. Use the living compiler documents for current status.


<a id="compiler-history-ak-phase6-restart"></a>

## Historical note: AK_PHASE6_RESTART

# A–K closeout and Phase 6 restart

The previously qualified macOS/Linux desktop release is the baseline. This
revision fixes scalar widening and `isclose` overflow, extends native GUI
images/geometry, and eliminates redundant temporary pointer-string vectors
in fallback LLVM emission. It does not certify every item in A–K.

| Phase | Explicit carryover |
|---|---|
| A | Persistent peer reputation and public swarm qualification |
| B | Aggregate conversion/tag consistency, full ABI ownership/effect audit |
| C | Generic methods, broader inference, unused-template validation |
| D | More general closures and propagation; snapshot captures remain intentional |
| E | Opaque type leakage, exhaustive FFI, formal concurrency model |
| F | Continuous differential, sanitizer, cross-platform and end-to-end validation |
| G | Optional bigint and further numerical portability/edge cases; scalar lowering in Phase 6 |
| I | Independent security review, sustained scalability, protocol and deployment extensions |
| K | Native Wayland and Windows platform ports; advanced layout, editable controls, full font shaping, accessibility and IME; GUI endurance and Torrent GUI parity |

No new language semantics are introduced to close out deferred features.
Retain the existing source semantics follow-up ledger and do not remove tests.
Native executables continue to use TJ's own GC, tasks and native runtime.

## Phase 6 priorities

1. 6.19/6.4: controlled compiler timings and allocation/RSS profiles; remove
   redundant fallback pointer formatting (first small change in this revision).
2. 6.16/6.17: compact remaining compiler instruction/semantic representations,
   lifetime-proven graph release and allocation reduction.
3. 6.18/6.20: deterministic parallel compilation and memory-bounded admission.
4. 6.9–6.13: broader escape analysis, traced aggregate slots, root compaction,
   materialization and ownership proofs. Preserve exception and GC semantics.
5. 6.5/6.6/6.14/6.15: native scalar lowering, runtime synchronization, GC
   pause/heap profiling, then default collector selection based on evidence.
6. 6.7/6.8: full networking, tasks, applications and release qualification.

Benchmark identical inputs, profile separate from timing, require output
checksums and deterministic IR within a revision. Distinguish Stage 0 vs
self-host comparisons from old vs new self-host comparisons. No improvement
is claimed without measurements. Keep previous qualified binaries for
same-machine comparisons; archive and runtime source checksums matter.

```sh
python3 bench/native_phase6_compiler_bench.py ./tjc ./tjc-stage2-rebuilt --collector generational --nursery-bytes 33554432 --trials 3 --groups 40 --profile-memory
python3 bench/native_phase6_scalar_bench.py ./tjc ./tjc-stage2-rebuilt
python3 tests/native_web_load.py --clients 64 --requests 50 --slots 64 --waves 10 --repetitions 3 ./tjc ./tjc-stage2-rebuilt
```


<a id="compiler-history-allocation-escape-preview"></a>

## Historical note: ALLOCATION_ESCAPE_PREVIEW

# TJ allocation escape and scalar replacement preview

This source revision extends the validated root-liveness preview. The new
transformations are experimental, opt-in, and implemented in the Go Stage 0
and TJ self-hosted LLVM generators. Unknown uses retain the managed heap ABI.

## Options

- `TJ_PRECISE_ROOTS=1`: restricted root-slot coalescing (existing).
- `TJ_ROOT_LIVENESS=1`: restricted backward local-slot liveness (existing).
- `TJ_STACK_BOXES=1`: promote reference-free immutable scalar boxes whose
  only non-root use is an audited noncapturing runtime reader.
- `TJ_SCALAR_REPLACE=1`: eliminate a fresh array and constant boxed lookup
  index when its complete local use chain proves identity unobservable.
- `TJ_DISABLE_NATIVE_OPT=1`: disables scalar roundtrip, stack boxes, and
  aggregate replacement; the separate root options remain independent.

These are compile-time environment variables, not executable runtime toggles.

## Escape proof and storage ABI

`internal/tj/stack_boxes.go` and `irStackBoxes` require a unique SSA box,
its original shadow-root mirror, and exactly one audited direct use.
Known readers include unbox/truth, unary/binary operations, and array/map
lookup *keys*. Index mutation, publication, aggregate stores, return,
identity observation, unknown calls and additional uses reject promotion.
Search windows are bounded; conservative prefix collisions may reject valid
candidates. General pointer aliases are not promoted by this pass.

A promoted box receives one 64-byte, 16-byte-aligned entry-block slot. The
runtime has compile-time size/alignment assertions and three compiler-private
initializers (`tj_scalar_stack_int`, `tj_scalar_stack_float`,
`tj_scalar_stack_bool`). No heap header, child reference, or GC root is used.
The slot is initialized at the original constructor site; all existing GC
polls are retained. At most 32 boxes per function are promoted. The scalar
reader summaries and their parallel wrappers must not capture the argument
or assume a heap header. This is not an ABI for arbitrary runtime calls.

`internal/tj/aggregate_replace.go` and `irReplaceFreshArrayRead` recognize
fresh arrays of 1–32 elements with a private compiler-owned entry buffer.
Every original element store must have its own shadow-root mirror. The
pass follows up to eight single-assignment local copy links; it proves each
slot's address is used only by its one store and one load, and counts every
SSA occurrence in the original function before rewriting. Only a final
constant, in-range, audited index read is accepted. Existing self-hosted
dead null initializers and their roots/polls are preserved. Unknown calls,
mutation, repeated reads, observable identity, dynamic or out-of-range
indices, return, nested escape and task publication retain heap allocation.
Selected elements preserve their original GC roots; pointer-returning reads
also keep the original result root. The array/index allocation and copy
mirrors are removed. For a typed read, the selected pointer is unboxed with
no intervening safepoint. This is restricted aggregate scalar replacement,
not general SROA or a whole-program points-to analysis. Pointer-containing
objects have not been moved to the stack.

The runtime profile additionally reports managed allocation requests and
cumulative requested payload bytes in the unified/parallel runtime. The
byte counter uses existing per-shard allocation publication batches and is
only updated when profiling is enabled. It excludes heap headers, slab
capacity, unmanaged/foreign allocations, and stack storage. Peak RSS is
measured independently per process by the benchmark.

## Build and test (macOS/Linux)

From the extracted `tj-src` root:

```sh
go test ./...
go build -o tjc ./cmd/tjc
env TJ_PRECISE_ROOTS=1 TJ_ROOT_LIVENESS=1 TJ_STACK_BOXES=1 TJ_SCALAR_REPLACE=1 sh selfhost/bootstrap.sh
python3 tests/native_root_liveness.py
python3 tests/native_allocation_escape.py
python3 bench/native_allocation_bench.py
```

If the all-options self-build is too slow, build a baseline compiler first:
`sh selfhost/bootstrap.sh` (without the optional flags), then run the
allocation regression and benchmark; those scripts explicitly set their own
flags for generated programs. This does not verify an optimized self-build.
The new regression verifies all four combinations of stack/aggregate flags,
with root options enabled in every combination; it checks emitted IR for
actual optimization markers, five positive aggregate cases and eight
negative cases, and global-disable precedence. Each program runs under GC
stress intervals 1 and 10. The aggregate fixture includes native task
publication and a selected managed string that must remain alive.

Focused sanitizers on macOS (Apple Clang lacks LeakSanitizer):

```sh
env TJ_PRECISE_ROOTS=1 TJ_ROOT_LIVENESS=1 TJ_STACK_BOXES=1 TJ_SCALAR_REPLACE=1 TJ_SANITIZER_STRESS_EVERY=1 TJ_SANITIZER_FIXTURES='native_stack_boxes_test native_aggregate_replace_test' sh scripts/test/test-native-sanitizers.sh all
```

On supported Linux Clang, add `TJ_SANITIZER_LEAKS=1`. The focused matrix
contains two compilers, two fixtures, three execution configurations and two
sanitizer groups (24 distinct configurations). The aggregate fixture runs a
native task; the scalar fixture itself has no tasks. This does not certify
all runtime features or every application.

## Verification recorded in this archive

See `verification/allocation-summary.md` (generated evidence, not in the source archive) and the `allocation-*` logs.
New Go tests and both differential harnesses passed. The latest Stage 2
compiler was built at O3 with optional code-generation passes disabled
while compiling the compiler itself; its self-compiled IR and same-link
native binary were byte-identical. The CLI/conformance suite ran with all
four optional flags enabled for generated applications. Attempts to emit
Stage 2 with all four passes enabled exceeded the execution environment's
limit, including with a higher GC threshold. An all-options-enabled
compiler bootstrap is **not yet verified** for this new revision.

The two focused fixtures passed 32/32 differential executions and 24/24
unique sanitizer configurations (one outer-tool-interrupted ASan run was
completed on retry). The four-way allocation benchmark passed 24 measured
trials and 8 warmups, with exact checksum 5001650000. No general performance
claim follows from this targeted workload.

Outstanding: whole-program escape/call graph analysis, general alias and
transitive aggregate graphs, stack allocation of pointer-containing managed
aggregates, arbitrary field/array scalar replacement, more comprehensive
sanitizer and leak matrices, outstanding Linux concurrency investigation,
and isolated root-liveness performance measurements. Retain opt-in flags.


<a id="compiler-history-architecture-iii-generic-ast-preview"></a>

## Historical note: ARCHITECTURE_III_GENERIC_AST_PREVIEW

# Architecture III — generic AST preview

This is an incremental source revision of Architecture II, not an architecture closeout. Both the Go seed and TJ self-host compiler remain in-tree. No native runtime, garbage collector, networking, math or GUI changes are intended. Existing ABI spellings and the specialization limit (256) are preserved. No version bump was made.

## Implemented paths

- Eligible free-function templates are parsed once into a declaration AST. Their full supported statement/expression bodies are cloned per specialization; only type slots are substituted. Ordinary value identifiers (including same-spelled value parameters and nested local bindings) are untouched. Specializations undergo the normal checker. The Go unit test verifies that the specialized declaration is not emitted as body tokens.
- Instance methods with independent method type parameters specialize against the receiver's declared class instance. Explicit type arguments and a simple, explicitly typed receiver binding are required. The class and method type scopes are separate. The specialized member remains in its owning class; private field access and distinct owners with the same method name are covered.
- Registered structural descriptors supply source-created generic aggregate, callable, tuple and sum instances to the type interners when their arguments are representable. Structural identity includes the kind, resolved owner and ordered child IDs, rather than ABI spelling. A Go unit test verifies opaque aliases and distinct owners.
- Inference uses the ordinary parser and checker for supported scalar expressions, and contextual expected types from whole-call typed bindings, assignments and returns to fill otherwise missing type arguments. Argument evidence has precedence. The normal checker still verifies the resulting specialization.

## Remaining gates

- Complete generic declaration ASTs for aggregate templates, dependent generic applications, recursive generic bodies, constraints and all statement forms. Unsupported free-function cases still use the existing token worklist; generic method bodies outside the supported AST subset are rejected.
- Full method inference, receiver expressions and inferred receiver bindings, static generic methods, and unrestricted dependent generic methods.
- Full lexical symbol resolution for every generic form, including lambda/match/propagation/tuple forms. The AST subset removes accidental substitution of ordinary value names, but the legacy path retains conservative collision rejection.
- Eliminate the remaining ABI-name decoder and string-based type/lowering interfaces. Direct descriptors are an incremental bridge, not removal of all mangled-name dependencies.
- Backend-wide symbol-ID lowering has not been implemented in this revision. Existing scope machinery remains in place.
- General constraint solving and nested expected-expression inference are not implemented; checker-driven evidence is limited to supported scalar expressions and whole-call contexts.

## Qualification

Run from the source root:

```sh
sh selfhost/bootstrap.sh
python3 tests/native_architecture_iii.py ./tjc ./tjc-stage2-rebuilt
python3 tests/native_architecture_generic_scopes.py ./tjc ./tjc-stage2-rebuilt
sh test.sh nightly ./tjc ./tjc-stage2-rebuilt
```

The new suite is also included in full/nightly qualification. It checks three optimization profiles, full and generational GC with allocation stress, and clean rejection of missing/conflicting evidence, escaped locals and incorrect generic method arguments. Local Linux testing passed with the Go compiler and a freshly Go-built native self-host compiler (Stage 1); this is not a claim of a reproducible Stage 2 bootstrap or macOS qualification.

## macOS qualification follow-up

Architecture III's original macOS run reproduced Stage 2 byte-for-byte and passed both architecture-specific suites. Nightly stopped at zero-based case 25 of `native_generic_functions.py`: the former rejection of a local value named like a type parameter. Case 27 (same-spelled function parameter) was also obsolete. Both are now positive instantiated execution checks under full/generational GC. The aggregate field collision rejection and all other negative cases remain intact.

Both frontends now avoid allocating a replacement token vector during generic method collection when no method declaration is present. The self-host compiler also skips method attachment when no specialization is pending. These are targeted overhead reductions, not a verified resolution of the reported 14m12s bootstrap versus 4m02s in Architecture II. Re-run bootstrap and the complete nightly suite, and compare phase timings and fresh benchmark results before declaring the performance regression resolved.


<a id="compiler-history-architecture-iv-preview"></a>

## Historical note: ARCHITECTURE_IV_PREVIEW

# Architecture IV — structural frontend and lowering preview

Baseline: the qualified Architecture III hotfix. This is an incremental implementation, not a complete elimination of all token-based generic handling or name-based lowering. The Go seed, native TJ compiler, independent C runtime and GC, mathematics, networking, BitTorrent and GUI remain in-tree; Tor is not reintroduced. No language version bump or unrelated semantics changes.

| Phase | Implemented in this revision | Remaining |
|---|---|---|
| IV.1 | Forward-only inference cursor, consolidated module/template preflight scans, per-module timing trace | Measure full selfhost bootstrap and profile other hotspots |
| IV.2 | Ordinary generic struct and enum declaration trees in addition to free functions | Generic classes/interfaces and sugar-rich/dependent declarations |
| IV.3 | Additional body-token-free specialization paths for those ASTs | Retire fallback worklist; dependent generic applications and complex forms |
| IV.4 | Existing hygienic AST cloning extended, fresh binding identities attached to checked AST nodes | Complete resolution for every synthetic node and legacy template construct |
| IV.5 | Both textual and structured native lowering prefer checker-issued symbol IDs for supported local bindings | Eliminate name fallback, shared synthetic nodes, remaining name-based nonlocal and VM resolution |
| IV.6 | Nested Option/Result argument descriptors normalized before aggregate type registration | Remove compatibility decoder and all ABI spelling dependencies |
| IV.7 | Method type inference from arguments, direct constructor receiver expressions | Arbitrary receiver expressions, contextual method-return inference and complete method-body grammar |
| IV.8 | Exact self-recursion with unchanged type arguments uses the current specialization AST identity, including recursive aggregate fields | Mutually recursive, transformed-argument and other dependent AST specializations |
| IV.9 | Reuse scope-aware expression evidence and structural argument matching for generic methods | Full checker-owned general constraint solving and nested expected-expression inference |
| IV.10 | Cached declaration call names; fewer label checks, scans and temporary vectors; reuse existing specialization cache | Full allocation profiling and compact lifetime improvements |
| IV.11 | Seed unit tests and native Stage 1 differential tests, frontend ablation, negative tests, GC/profile coverage | Full new Stage 2 reproducibility and macOS nightly qualification |

The exact-self transformation recognizes the explicit declaration name followed by its own ordered parameter list. Free functions must use a direct call. It inserts a reserved compiler-only AST marker at declaration parsing, then binds it to the concrete specialization during cloning. Nonidentical and unsupported applications still use the legacy worklist with its existing specialization limit. The fast frontend can be compared against the reference scans with `TJ_COMPILER_FRONTEND_SCAN=0 TJ_COMPILER_SCOPE_CURSOR=0`; `TJ_COMPILER_TEMPLATE_PREFLIGHT=0` additionally disables reference preflight. Enable `TJ_COMPILER_FRONTEND_TRACE=1` to print lex, import/visibility and expand/parse time per module (the import phase includes transitive dependency processing). The Go seed does not implement these selfhost ablation switches.

## Qualification

```
sh selfhost/bootstrap.sh
python3 tests/native_architecture_iv.py ./tjc ./tjc-stage2-rebuilt
python3 tests/native_architecture_iv_frontend_bench.py ./tjc-stage2-rebuilt --functions 150 --trials 3
sh test.sh nightly ./tjc ./tjc-stage2-rebuilt
```

The IV suite checks optimized and unoptimized native behavior, GC stress, exact-self recursion, recursive aggregate fields, generic enum construction, same-spelling shadowing, method inference, constructor receivers and ordinary methods with the same name. It also compares IR within each compiler with reference scans enabled, and tests clean rejection of conflicts and escaped locals. Full/nightly includes the new suite. The frontend benchmark warms up, alternates configuration order, verifies identical IR and independently checks the native program output. It does not compare against an Architecture III binary or measure full bootstrap. A development snapshot on Linux showed 0.19/0.20 seconds fast versus 1.82/1.73 seconds reference checking 150 inferred calls; these exploratory results are not a macOS prediction.


<a id="compiler-history-architecture-typed-completion-preview"></a>

## Historical note: ARCHITECTURE_TYPED_COMPLETION_PREVIEW

# Unified typed pipeline completion preview

This preview continues the Unified Backend opt-in path (`TJ_COMPILER_EXTENDED_TYPED=1`). Default native compilation retains its qualified compatibility path. This is not a strict unified release.

## Changes

- Both typed lowerers now carry contextual types through nonempty array/map literals, aggregate fields and assignments, including boxed `any` values. Map lookup, presence, key snapshots and iteration signatures are checked against the concrete collection/key type. String and byte indexing reuse the verified sequence-read instruction.
- Expanded typed lowering supports mutable string concatenation and checked compound aggregate updates. Receiver and key are evaluated once, RHS precedes the old-value read, and the existing runtime error ABI is retained. No unrelated language semantics are changed.
- The native render scheduler uses the expanded body limit rather than an unconditional 16-statement limit. Private accessor and speculative scalar-call heuristics remain bounded.
- The verifier uses iterative immediate dominators and tree intervals rather than a per-function quadratic dominance matrix. The Go suite compares the resulting dominance relation against an independent set-intersection oracle on 300 seeded graphs. The native qualification suite exercises the matching algorithm through loops, exception/GC regressions, and IR verification.
- Native type registration caches expanded-mode policy; the runtime ABI verifier and lowerer reuse resolved runtime specifications. Verification after transformations remains mandatory.
- The new qualification exercises both compilers, three optimization levels, two collectors, forced collections, four metadata/arena/worker ablations, and reference output parity. Native performance and scalability scripts now accept explicit expanded-mode flags.

## Release gate

`sh selfhost/strict-bootstrap.sh` performs a fresh strict Stage 0 -> Stage 1 -> Stage 2 -> rebuilt Stage 2 pipeline, without replacing previously built compiler binaries. It requires both `TJ_COMPILER_REQUIRE_TYPED=1` and `TJ_COMPILER_REQUIRE_UNIFIED=1`. The latter implies strict body lowering and rejects the existing intermediate-text finalization boundary in both compilers. These checks must eventually be replaced by a verified module-wide typed pipeline, not by removing the gate. No compatibility retry is permitted.

`python3 scripts/release/package-source.py output.zip` requires the strict bootstrap to succeed before packaging. `--preview` is an explicit development-only bypass of release qualification. It does not imply a strict release pass.

In this preview the strict gate is **blocked**, not passed. Strict source-body qualification is distinct from strict module qualification. Hybrid bootstrap success and direct metadata counters do not demonstrate complete typed instruction coverage. The current escape/noncapture model remains conservative; unsupported aliases, generated wrappers/clones and text-based finalization still need migration. The full unified backend, complete GC and escape migration, and legacy retirement are outstanding.

Use `TJ_COMPILER_TYPED_COVERAGE=1 TJ_COMPILER_FINAL_TRACE=1` on a full-source expanded emit to audit remaining named fallback functions and direct call/function counts.


<a id="compiler-history-architecture-v-critical-preview"></a>

## Historical note: ARCHITECTURE_V_CRITICAL_PREVIEW

# Architecture V critical performance preview

Baseline: qualified Architecture V preview. This revision works on V.1–V.8 and V.11, not an assertion that these architectural migrations are complete. V.9, V.10 and V.12 remain outside scope. No public language semantics or YAML/library changes are intended.

## Default changes

- The compiler process enables a bounded cache of immutable integers, strings of at most 64 bytes, booleans and null. Two 4096-entry direct-mapped tables compare the actual value/bytes before hits, including embedded NUL. Cache entries remain ordinary managed objects, explicitly rooted in the collector. Collision eviction does not invalidate live references. Inserts stop before parallel worker publication; misses allocate normally. The ordinary application entry point does not enable the cache. `TJ_COMPILER_VALUE_CACHE=0` disables it for controlled ablation. Cache hit totals are emitted only through runtime profiling. This is reuse, not unmanaged allocation or a replacement collector.
- Packed compiler reads already had an unboxed index path. Both native emitters now also lower eligible integer packed writes to typed runtime entry points, preserving evaluation order, bounds/range checks, and locking. `TJ_COMPILER_RAW_WRITES=0` selects the boxed path. Catch/error-sensitive and unsupported operand paths remain conservative.
- Parameter-symbol and structural type-argument metadata now use packed handles in the shared AST edge arena. Existing parameter objects and remaining AST managed columns are not migrated. Direct packed-edge access is used for eligible merged module roots; not all materializing list consumers are removed.
- Both frontends accept literal indexing in otherwise eligible generic declaration AST bodies. Complex dependent applications and other unsupported forms still use legacy token specialization.
- Native fallback expression emission reuses inferred scalar type and kind information rather than repeating it. Complete direct structured typed IR remains unfinished.

## Experimental paths (off by default)

- `TJ_COMPILER_PACKED_LEX=1`: ASCII lexer can emit directly into packed numeric token columns, bypassing the object-token preprocessing stage for conservatively eligible modules. Modules that need rewriting materialize the compatibility token representation; non-ASCII input uses the Unicode lexer. `TJ_COMPILER_FRONTEND_TRACE=1` identifies direct packed modules.
- `TJ_COMPILER_EDGE_COMPACT=1`: before AST publication, repack child, alternate, parameter-symbol and type-argument ranges into one new arena, preserving node IDs and aliasing and releasing the obsolete edge buffer to GC. No unsafe bulk free; general compiler lifetime arena migration remains open. `TJ_COMPILER_FRONTEND_DETAIL=1` reports old/new packed words.
- `TJ_COMPILER_CHUNK_LINES=1`: build LLVM pass input lines from emitter chunks without first joining the full module. The existing line pass and textual lowering reference paths remain. This is not a full typed-IR rewrite.

These paths are opt-in until controlled measurements justify default activation. The new tests assert byte-identical IR across settings and both compilers, diagnostic parity, GC stress, bounded cache retention, cache eviction, raw write operand order and ordinary application isolation. A matching IR hash on a fixture is not a proof of universal correctness.

## Qualification

`python3 tests/native_architecture_v_closeout.py ./tjc ./tjc-stage2-rebuilt` (also in full/nightly). Benchmark the same binary with cache off/on using `bench/native_phase6_compiler_bench.py ... --ablate-value-cache --require-identical-ir --profile-memory`; compare against the qualified Architecture V compiler separately, and rerun `bench/native_architecture_v_scaling.py`. Bootstrap now logs Stage 0 build, Stage 1 build, Stage 2 emit/link, rebuilt emit/link and verification durations individually. The local Linux measurements are not macOS results. Retain the Go Stage 0 reference and native runtime/GC. Full token conversion, general generic AST specialization, all contiguous metadata, general lifetime arena allocation and complete structured lowering remain open.


<a id="compiler-history-architecture-v-preview"></a>

## Historical note: ARCHITECTURE_V_PREVIEW

# Architecture V compact compiler preview

Baseline: Architecture IV tuning. This is an incremental migration, not a completed rewrite. Both the Go bootstrap compiler and independent native compiler are retained. No public language semantics, library APIs, or YAML changes are intended.

- V.1: Experimental numeric token IDs and packed positions after expansion, selected by `TJ_COMPILER_PACKED_TOKENS=1`. Token text and spellings remain strings. Lexer and pre-expansion token processing remain object based; the packed path is opt-in pending further profiling.
- V.2–V.3: Extend existing packed AST scalar columns with a shared append-only packed edge arena. Child and alternate columns hold numeric handles; each range stores a count followed by its node IDs. Offset zero denotes empty. Published ranges are immutable, and sealing freezes the shared storage. Replaced/dead ranges live until the AST is released; parameter lists and other managed columns are not yet migrated.
- V.4: Expand conservative declaration AST specialization to simple class/interface forms in both frontends. Replace the compiler's tuple-return parsing helper with a typed record to avoid unnecessary generic expansion on the compiler's own source. Dependent applications, complex class bodies and other unsupported declaration forms still use the legacy worklist.
- V.5–V.7: Typed scalar indices reach the packed-read runtime helper without boxing in both native emitters. Existing bounds/type checks and locking remain. Cache AST kind discriminants in hot expression lowering. Structured lowering remains bounded; the textual fallback and remaining managed temporary values are not eliminated.
- V.6: Shared edge lifetime is the owning AST; existing prune/seal and compiler arenas remain. No general-purpose unmanaged allocator introduced.
- V.8: Reuse line vectors through interprocedural escape, pending-error propagation, and optional parallel wrapping. `TJ_COMPILER_LINE_PIPELINE=0` uses reference text joins/splits. `TJ_COMPILER_ERROR_FASTPATH=0` disables nonfallible-function skip. This is still a line-oriented backend, not fully direct typed IR.
- V.13: `bench/native_architecture_v_scaling.py OLD NEW --groups 40,120,240 --trials 3 --report-json PATH` runs alternating equivalent-work benchmarks with identical emitted IR required; stores all trials, RSS and separate allocation profiles. Full self-host bootstrap profiling complements this synthetic corpus.
- V.14: `tests/native_architecture_v.py` tests emitted IR with packed tokens, error fast path and line-pipeline switches, class specialization behavior under full and generational GC, and invalid input. Included in full/nightly qualification. Full Stage 2 reproducibility must be separately checked with `sh selfhost/bootstrap.sh`.

V.9–V.12 and unrestricted AST specialization, fully packed tokens, complete arena allocation and direct typed lowering remain open. Do not infer a performance improvement without controlled timing.


<a id="compiler-history-architecture-v-structural-preview"></a>

## Historical note: ARCHITECTURE_V_STRUCTURAL_PREVIEW

# Architecture V structural preview (V.4–V.9)

Baseline: the qualified V Critical revision. The bounded compiler-only immutable
value cache remains enabled. No public runtime or standard-library changes.

- V.4: declaration ASTs retain explicit dependent application descriptors (owner
  and ordered formal slots); supported applications of previously declared
  templates are resolved before cloning the declaration. Match and simple catch
  bodies, aggregate fields, and concrete sum-type arguments receive broader AST
  coverage. The existing worklist and token fallback remain for forward and
  mutually recursive references, transformed arguments, unsupported inferred
  calls and other unsupported declaration/body forms. This is not removal of
  the entire legacy specialization system.
- V.5: hot native lowering paths reuse integer edge handles/counts and node kind
  lookups. Existing packed unboxed operations remain; general boxing remains.
- V.6: AST pruning follows default expressions and clears dead metadata. The
  driver hands off a text-only module draft to finalization, allowing prior AST
  and emitter graphs to become unreachable before the next compiler epoch.
  Collection is still managed by TJ GC; this is not an explicit bulk-free arena
  implementation. Optional edge compaction remains available.
- V.7: both structured lowerers accept checked lexical shadowing and explicitly
  typed empty arrays. General textual fallback remains necessary.
- V.8: chunk-to-line conversion also discovers required runtime declarations;
  module draft chunks are cleared before final passes. Chunk-line processing is
  still opt-in (TJ_COMPILER_CHUNK_LINES=1); the ordinary line pipeline remains.
  IR finalization is timed separately and includes escape summaries, so these
  timings must not be summed as independent phases.
- V.9: normal structural registration uses canonical descriptors rather than
  decoding ABI spellings. Explicit TJ_COMPILER_TYPE_DECODE=1 retains the legacy
  compatibility model. Mangled ABI spellings are still used in emission and
  diagnostics. Structured binding lookup respects positive resolved symbol IDs;
  name-based compatibility paths remain for synthetic/unresolved nodes.

Qualification: `python3 tests/native_architecture_v_structural.py ./tjc
./tjc-stage2-rebuilt` exercises dependent ASTs, cross-module cases, profiles and
GC stress, direct typed lowering, malformed types and structural model checks,
plus IR ablations for decoder, line/chunk processing, pruning/compaction and
worker configuration. Full and nightly suites include this test. Older
structural-model tests now explicitly register descriptors and separately test
legacy decoding. Run a reproducible bootstrap and the equivalent-work benchmark
against the V Critical baseline before enabling additional experimental paths.


<a id="compiler-history-backend-migration-preview"></a>

## Historical note: BACKEND_MIGRATION_PREVIEW

# Indexed backend migration preview

This revision extends Architecture V Structural. It is not the removal of
legacy textual lowering. Keep the Go reference compiler, self-hosted compiler,
standalone native ABI, independent GC, and compiler-only value cache.

## Mandatory finalization

The self-hosted compiler imports call positions, numeric callee and block
identities, local error-check state, function ranges, and runtime guard policies
into a packed index. A reverse call graph propagates error effects to a fixed
point, including recursive SCCs; unknown/indirect calls remain conservative.
Error sites and affected phi predecessors are computed before rendering. The
renderer inserts error branches and runtime locks in the same walk, preserving
pending-error checks outside the runtime lock. Runtime declaration selection is
shared with existing lowering. Stack-slot edits from interprocedural escape
analysis and global declarations are emitted at their original numeric sites
rather than rebuilding the module before mandatory passes.

The default is indexed/fused finalization. `TJ_COMPILER_INDEXED_FINALIZE=0`
selects the existing textual reference pipeline. `TJ_COMPILER_LINE_PIPELINE=0`
and `TJ_COMPILER_ERROR_FASTPATH=0` retain their reference roles.
`TJ_COMPILER_FINAL_TRACE=1` reports chunk import, escape, index, effect
propagation, rendering, and serialization (some timers are nested). The Go
compiler retains its existing finalization implementation.

## Direct typed lowering

Both compiler IR models support a verified integer-to-double `sitofp` operation.
Contextual conversions are lowered directly for supported call arguments,
assignments, explicit declarations and returns, including integer numeric map
keys. Contextually typed empty array/map literals can stay in verified typed IR.
Type checks and evaluation order are preserved. The existing general fallback
remains in place for unsupported functions and constructs.

## Qualification

`tests/native_architecture_backend.py` checks direct typed lowering, runtime
execution under both collectors and four optimization profiles, error/parallel
reference ablations, writer/worker settings, and explicit stack-slot edits.
`bench/native_phase6_compiler_bench.py --ablate-finalization --finalization-trace`
compares the same compiler executable with its reference path. Pass a generated
selfhost/compiler_driver.tj via `--compiler-source` for a full-source comparison.
`tests/native_backend_compare.py OLD NEW` alternates native execution trials
using the current source/runtime for both compilers and verifies checksums and
HTTP bodies. No library or runtime code is changed by this revision.

## Remaining migration

Call metadata still originates from LLVM text; this is not a unified typed
instruction/operand arena. GC insertion and escape proofs still include legacy
text processing. Full language lowering, exception and task IR, all numeric
runtime declarations, direct serialization from typed instructions, and bulk
IR-arena reclamation remain open. Remove the compatibility backend only after
coverage and differential qualification justify it.


<a id="compiler-history-compiler-scalar-optimization-preview"></a>

## Historical note: COMPILER_SCALAR_OPTIMIZATION_PREVIEW

# Restricted scalar optimization — validation preview

This is a testing preview, not a fully verified release. Conservative GC root management, heap allocation for escaping/uncertain values, existing writer gates and opt-in unified ABI are retained. No broader stack allocation or migration change is enabled. Disable the scalar optimization with `TJ_DISABLE_NATIVE_OPT=1` when compiling.

## Verification
See `verification/compiler-final-*`, `verification/compiler-current-*` and `verification/compiler-release-*` for the compiler revision's results. Older logs are historical and must not be counted as new results.

- Go tests, full O3 bootstrap, reproducibility, 24 conformance cases, restricted optimizer negative checks, scalar differential tests and focused scalar ASan/UBSan/TSan passed in earlier validation.
- Scalar benchmark (Linux, five alternating trials, generated applications O3): Stage 0 disabled/optimized 60.782/7.772 ms; self-hosted O1 compiler 57.507/9.176 ms. Microbenchmark only.
- Stage 2 scalar TSan exit 0 (three configurations).
- Extended parallel GC TSan: Stage 0 four-worker fiber fixture timed out at 20s, exit 124. No race report before timeout; not a pass. Other extended configurations not completed.
- Lightweight and migration matrices interrupted in cancellation fixtures. Retry lightweight interrupted later in pthread cancellation. Isolated cancellation fixture passed 3/3 with optimizer enabled and 3/3 disabled; binaries byte-identical. No completed new full matrix.
- Stage 0 and Stage 2 parallel GC fixture IR identical with optimization enabled/disabled. Runtime C identical to lifecycle baseline. Does not establish general safety or diagnose hang.
- Network protocol group passed both stages; full network and hybrid suites not completed for this revision.

## Reproduce
```
go test ./...
go build -o tjc ./cmd/tjc
sh selfhost/bootstrap.sh
python3 tests/native_scalar_roundtrip.py
TJ_SANITIZER_STRESS_EVERY=100 TJ_SANITIZER_FIXTURES=native_gc_parallel_test TJ_GC_WORKERS=4 sh scripts/test/test-native-sanitizers.sh tsan
sh scripts/test/test-native-lightweight.sh
TJ_MIGRATE_FIBERS=1 sh scripts/test/test-native-lightweight.sh
sh scripts/test/test-network-regression.sh
sh scripts/test/test-hybrid-network.sh
```
Do not replace the verified lifecycle baseline until the remaining checks pass. macOS has not been tested for this compiler revision.


<a id="compiler-history-compiler-tuning-preview"></a>

## Historical note: COMPILER_TUNING_PREVIEW

# Compiler tuning preview (after Architecture IV)

This revision retains the qualified Architecture IV language feature set, native runtime, Stage 0 seed, and YAML configuration module. It does not complete the structural generic migration or change language semantics.

## Changes

- Reuse parser lookahead for statement dispatch and Pratt postfix/operator dispatch, and avoid a second temporary vector when forming call nodes.
- Share parser-owned empty node/parameter vectors by default (`TJ_COMPILER_EMPTY_VECTORS=0` restores separate empty vectors; compact AST mode continues to use its established sentinel). These vectors are immutable by convention; mutable builders remain separate.
- Reduce generic-token scan work for irrelevant token kinds and avoid method dispatch probes when no generic methods exist in the current template context.
- Reuse validated escape-summary signatures and omit worklist entries for functions with no managed-pointer formal parameters. They cannot own managed-parameter proofs. The existing conservative escape rules remain unchanged.
- Avoid parsing non-call lines in direct-call analysis. Keep exact emitted output as a regression requirement on representative fixtures.
- `TJ_COMPILER_FRONTEND_DETAIL=1` reports separate template expansion, builtin sum expansion, and AST parse durations. The CLI diagnostic comparison isolates both detailed and coarse tracing.
- Include a small file-backed YAML example (`examples/yaml_config.yaml` and `examples/yaml_config_demo.tj`). YAML remains an optional TJ module and its full 1.2 compliance / dedicated representation are deferred.

## Qualification

`python3 tests/native_compiler_tuning.py ./tjc ./tjc-stage2-rebuilt` verifies identical IR with parser empty-vector sharing on/off at O0 and O3. Run `python3 tests/native_escape_summaries.py ./tjc ./tjc-stage2-rebuilt` for the existing positive/negative escape proofs and GC matrix. The tuning test is also included in full/nightly qualification.

For controlled comparisons, keep both compiler executables and run `python3 bench/native_phase6_compiler_bench.py OLD NEW --trials 3 --groups 40 --pointer-corpus --collector generational --nursery-bytes 33554432 --workers 1 --profile-memory --require-identical-ir`. Separate the measured benchmark from unrelated jobs. Bootstrap is a distinct large-source workload: use `TJ_COMPILER_FRONTEND_TRACE=1 TJ_COMPILER_FRONTEND_DETAIL=1` during bootstrap to locate the remaining overhead. Small-corpus gains cannot establish self-bootstrap speedup.

## Outstanding

Full AST-only specialization, complete symbol-ID lowering, structural type identity and inference are still incomplete. Compiler allocation/GC pressure, compact token and AST representation, typed IR lowering, and deterministic compilation of large modules remain priorities. Do not change GC semantics or retire Stage 0 for performance reasons. No platform-wide performance guarantee is made.


<a id="compiler-history-computed-mutation-preview"></a>

## Historical note: COMPUTED_MUTATION_PREVIEW

# Computed integer mutation preview

This revision extends the controlled mutation pass in Stage 0 and the self-hosted compiler. A bounded sequence of integer scalar loads and arithmetic/bitwise operations may precede a rooted integer box used by a constant-index private array write. The existing exact-use, private-slot, root-mirror, bounds, and contiguous-use checks remain in effect. The computations, integer box, roots, and polls are retained; only the array object and audited accesses are replaced. Arbitrary calls, branches, dynamic indices and escaping arrays are not enabled by this change.

## Verification on Linux

- `go test ./...` passed.
- Stage 1, Stage 2 and rebuilt Stage 2 generated; Stage 2 binaries compare byte-for-byte.
- `tests/native_array_mutation.py` passed on all four compilers, each with two root configurations, two scalar replacement configurations and two GC stress values (32 execution cases).
- Focused ASan/UBSan mutation fixture passed on Stage 0 and rebuilt Stage 2, each in three scheduler/TLAB configurations.
- Computed mutation benchmark, seven executions per mode, identical checksum; see `verification/computed-mutation-benchmark.log`.

This is not a full release validation: full bootstrap smoke/conformance suite, comprehensive sanitizer/TSan, networking, and fresh macOS validation were not run. Automatic escape summaries, interprocedural escape analysis, pointer-containing stack objects/GC tracing and general structure/class scalar replacement remain unimplemented. The native C runtime was not modified. Historical verification logs are inherited from the supplied baseline; new logs begin `computed-mutation-`.

## Reproduce

```sh
sh selfhost/bootstrap.sh
python3 tests/native_array_mutation.py ./tjc ./tjc-stage2-rebuilt
TJ_PRECISE_ROOTS=1 TJ_ROOT_LIVENESS=1 TJ_STACK_BOXES=1 TJ_SCALAR_REPLACE=1 TJ_SANITIZER_FIXTURES=native_array_mutation_test sh scripts/test/test-native-sanitizers.sh asan ./tjc ./tjc-stage2-rebuilt
```


<a id="compiler-history-controlled-mutation-preview"></a>

## Historical note: CONTROLLED_MUTATION_PREVIEW

# Controlled array mutation and alias escape preview

This revision builds on the Shared Index preview, retaining textual LLVM IR, the shared incremental occurrence index, reusable liveness storage, and the bytecode VM. No runtime ABI change is required.

With `TJ_SCALAR_REPLACE=1`, both compiler implementations can replace a fresh private fixed array with its existing rooted element buffer for contiguous constant-index reads and literal integer writes. Private single-assignment alias chains are supported. The analysis accounts for every reference to the array, alias slots and lookup keys before editing instructions. The independently rooted write value, element roots and GC polls are retained. Unrecognized uses, escaping references, dynamic or invalid indices, computed write values, string writes and unsupported control flow remain on the heap. The bounded multiple-access path accepts at most 32 accesses. Exact identifier occurrence counts also replace conservative prefix counts in production scalar passes.

The optimization is experimental and opt-in. It does not implement general interprocedural escape inference, stack-resident managed objects, or structure/class scalar replacement.

## Verification commands

Run from the repository root:

```sh
go test ./...
go build -o tjc ./cmd/tjc
env TJ_PRECISE_ROOTS=1 TJ_ROOT_LIVENESS=1 TJ_STACK_BOXES=1 TJ_SCALAR_REPLACE=1 sh selfhost/bootstrap.sh
python3 tests/native_array_mutation.py
python3 tests/native_multiple_reads.py
python3 tests/native_ir_index.py
python3 tests/native_root_liveness.py
python3 tests/native_allocation_escape.py
python3 tests/native_parallel_detection.py
python3 bench/native_multiple_reads_bench.py --mutation
python3 bench/native_multiple_reads_bench.py --aliases
python3 bench/native_allocation_bench.py
python3 bench/compiler_phase_bench.py --mode baseline --mode all --trials 3 --timeout 300
```

Focused sanitizers (add `TJ_SANITIZER_LEAKS=1` on supported Linux toolchains, not Apple Clang):

```sh
env TJ_PRECISE_ROOTS=1 TJ_ROOT_LIVENESS=1 TJ_STACK_BOXES=1 TJ_SCALAR_REPLACE=1 \
    TJ_SANITIZER_FIXTURES='native_array_mutation_test native_multiple_reads_test native_stack_boxes_test native_aggregate_replace_test native_scalar_roundtrip_test' \
    sh scripts/test/test-native-sanitizers.sh all
```

See `verification/mutation-summary.md` (generated evidence, not in the source archive) for the Linux results and limitations.


<a id="compiler-history-direct-backend-preview"></a>

## Historical note: DIRECT_BACKEND_PREVIEW

# Direct structured backend preview

Baseline: structured backend preview. This revision extends the verified typed
path; it is not a complete migration or removal of the compatibility emitter.

- Structured renderers provide explicit call sites, block identities, phi
  predecessors and cleanup information to the indexed finalizer. It skips
  rediscovering those body instructions from LLVM text. Legacy bodies still
  use the previous import/index path; LLVM strings remain the emitted payload.
- Verified scalar functions use direct rendering with the corresponding GC
  frame/poll or leaf region policy. Scalar specialization clones retain their
  previous path.
- Mutable managed locals use traced root slots in both compilers. This expands
  typed lowering without changing source language semantics. General field
  effects conservatively reject root-slot alias operations until alias tracking
  can model them.
- Typed noncapture facts in both compilers feed the existing escape-summary
  dependency solver. Unknown operations, returned parameters, multiple operand
  occurrences and mutable root-slot aliases fail closed. Legacy bodies still
  use text analysis, and typed bodies do not use the legacy scalar-box rewrite.
- `TJ_COMPILER_DIRECT_METADATA=0` retains reference metadata/escape discovery
  and scalar rendering. `TJ_COMPILER_TYPED_MUTABLE=0` retains the previous
  managed-local fallback. `TJ_COMPILER_FINAL_TRACE=1` reports direct/total
  function and call counts. These are coverage metrics, not completion claims.

Remaining: unify all scalar/managed instructions and ABI declarations in a
single numeric arena, complete lowering of unsupported constructs and clones,
model all GC/escape/exception/parallel effects on that representation, and
serialize only after optimization. Textual payloads and the legacy fallback
must remain until those changes pass the whole source corpus and reproducible
bootstrap. No runtime, library or public ABI change is intended.

Qualification: `python3 tests/native_architecture_direct_backend.py ./tjc
./tjc-stage2-rebuilt`. The suite compares direct/reference IR with multiple
workers and storage configurations, exercises mutable locals under both GC
modes and four optimization profiles, and asserts actual direct coverage.
`bench/native_phase6_compiler_bench.py --ablate-direct-metadata` compares the
same compiler in both modes. Use identical source, collector and workers.


<a id="compiler-history-indexed-compiler-preview"></a>

## Historical note: INDEXED_COMPILER_PREVIEW

# Indexed compiler and Linux bootstrap preview

The bytecode VM remains in the tree as an independent semantic reference. It is not used to execute native applications; a future interpreter or REPL is deliberately deferred.

## Changes

- Stage 0 and self-hosted LLVM backends count IR identifiers with occurrence indexes instead of repeated whole-function searches. The closed prefix proof used by scalar/stack-box passes is preserved. Exact identifier counts include comments conservatively.
- Local root liveness indexes direct loads/stores and block associations, rejects ineligible local addresses early, then propagates liveness through a predecessor worklist. SSA/aggregate roots are still conservative. The analysis does not attempt arbitrary interprocedural escape proofs.
- The self-hosted checker and IR generator index function/type declarations with one-based entries (zero means missing). First-declaration lookup remains unchanged. The native CLI checks each AST once; the separate `emitLLVM` API used by smoke programs still validates its input.
- Self-hosted IR generation marks parallel-runtime requirements when actual task/synchronization calls are emitted. Text constants such as `call ptr @tj_task_spawn(` no longer spuriously activate the parallel runtime. `TJ_UNIFIED_RUNTIME=1` still forces the parallel runtime. The Go backend already checked actual call instructions.
- Native immutable text operations avoid unnecessary copies; cached text lengths are used for indexing and substring bounds, and split allocates each resulting string directly. The runtime source and Stage 0 embedded runtime are kept byte-identical. Text constructors retain the NUL-terminated, no-embedded-NUL invariant.
- Documentation is organized under `docs/`; historical release notes are retained. `README.md`, `LICENSE`, `VERSION`, build scripts and sources remain at their established locations.

## Profiling

The following optional diagnostics are emitted to stderr, never to generated IR:

- `TJ_COMPILER_PHASE_TRACE=1`: loading/parsing, checking and instruction generation durations (milliseconds).
- `TJ_COMPILER_PASS_TRACE=1`: per-function scalar, aggregate, stack, root-compaction and local-liveness durations. This is a diagnostic mode and adds overhead.

Use `bench/compiler_phase_bench.py` to measure whole-process LLVM IR emission (not Clang linking). The benchmark alternates order and checks deterministic IR hashes across repeated trials. For example, after building Stage 2:

```sh
python3 bench/compiler_phase_bench.py --compiler ./tjc-stage2-rebuilt \
    --mode baseline --mode all --trials 3 --timeout 300
```

To isolate one pass, select `--mode roots`, `--mode liveness`, `--mode stack`, `--mode aggregate` or `--mode scalar-off`. Baseline retains the original default scalar optimization. Select a smaller input with `--source examples/native_local_roots_test.tj` for a quick smoke check.

In an instrumented intermediate Linux build, the optimizer spent 42.396 seconds in local liveness, 16.750 seconds in stack-box analysis, 12.551 seconds in root compaction, 11.413 seconds in scalar analysis, and 2.608 seconds in aggregate analysis. These are diagnostic totals for one run, not isolated speedups or final revision benchmark results. A longer bounded run completed where the earlier 18–20 second trials did not; short timeouts were not evidence of a deadlock. The final self-hosted runtime-selection correction avoids additional false parallel-wrapper processing and unnecessary locks in the compiler executable.

## Regression commands

From the source root:

```sh
go test ./...
go build -o tjc ./cmd/tjc
env TJ_PRECISE_ROOTS=1 TJ_ROOT_LIVENESS=1 TJ_STACK_BOXES=1 TJ_SCALAR_REPLACE=1 \
    sh selfhost/bootstrap.sh
python3 tests/native_root_liveness.py
python3 tests/native_allocation_escape.py
python3 tests/native_parallel_detection.py
python3 tests/indexed_string_methods_integration.py ./tjc ./tjc-stage2-rebuilt
```

The new `examples/native_string_fastpath_test.tj` checks unchanged/trimmed strings, search and predicate edge cases, empty split fields, joins and cached substring lengths. The focused sanitizer fixtures can be selected with:

```sh
env TJ_PRECISE_ROOTS=1 TJ_ROOT_LIVENESS=1 TJ_STACK_BOXES=1 TJ_SCALAR_REPLACE=1 \
    TJ_SANITIZER_STRESS_EVERY=1 \
    TJ_SANITIZER_FIXTURES='native_local_roots_test native_stack_boxes_test native_aggregate_replace_test native_string_fastpath_test native_parallel_detection_test' \
    sh scripts/test/test-native-sanitizers.sh all
```

Set `TJ_SANITIZER_LEAKS=1` on supported Linux toolchains; Apple's Clang does not support LeakSanitizer on macOS. Focused tests do not establish absence of all memory or concurrency defects.

## Linux verification

The all-options-enabled O3 self-hosted compiler and its independent rebuild matched byte-for-byte on Linux. The initial traced combined script stopped at an exact stderr comparison; the CLI harness now suppresses phase tracing, and `sh selfhost/verify-bootstrap.sh` passed against the same binaries. This command verifies existing binaries only; a full rebuild still uses `sh selfhost/bootstrap.sh`. All 60 focused sanitizer executions and 40 measured allocation benchmark executions passed. See the detailed verification summary (`verification/indexed-summary.md`, generated evidence not in the source archive).

## Remaining scope

The optimization flags remain opt-in. General inferred interprocedural escape summaries, pointer-containing stack objects and their tracing metadata, and broader structure/class scalar replacement have not been implemented. Compiler-analysis overhead remains substantial in large functions. A shared mutable use-definition index and a sparse liveness insertion representation are further opportunities. Historical Linux concurrency timeouts and comprehensive sanitizer/leak coverage remain separate verification items.


<a id="compiler-history-interprocedural-escape-preview"></a>

## Historical note: INTERPROCEDURAL_ESCAPE_PREVIEW

# Interprocedural escape preview

This revision extends the controlled/computed-mutation compiler with automatically inferred per-parameter escape proofs and a conservative interprocedural promotion pass in both Stage 0 (Go) and the self-hosted LLVM generator. The new pass is opt-in. No runtime, GC, bytecode VM, or task scheduler source was changed.

## Scope and safety

Enable `TJ_INTERPROCEDURAL_ESCAPE=1` together with `TJ_STACK_BOXES=1`. `TJ_DISABLE_NATIVE_OPT=1` overrides both. The pass runs on compiler-generated LLVM IR before parallel-runtime wrappers are substituted. It recognizes direct calls to known functions, proves individual managed parameters through their original argument slot and direct loads, and propagates proofs through a bounded fixed-point iteration. Audited scalar runtime consumers and scalar-only uses of a boxed index result are accepted. Unknown consumers, escaping returns, publication, indirect calls, stored aliases, and unresolved recursive forwarding fail closed. Positive and negative call sites are checked separately, including a function with one escaping parameter and one read-only parameter.

Only fresh integer, float and Boolean boxes whose exact SSA uses match the proof may move into aligned, reference-free stack storage. A root mirror can remain in the compiler-generated root frame; these scalar boxes contain no managed children. Pointer-containing objects, general aggregate promotion, arbitrary alias propagation, field helpers, and recursive-SCC summaries are not enabled. Bounds on proof rounds, function size, parameters, aliases, distance from construction to call, and promotions per function limit compile-time cost. These conservative limits can miss safe opportunities without changing behavior.

## Nested-loop correctness

The self-hosted emitter formerly marked the last appended loop inactive when leaving a loop. Nested loops leave their records in the list, so the wrong record could be deactivated. The generator now records each while/for loop's own index before descending into its body and deactivates exactly that record on exit. The nested-loop regression includes outer and inner break/continue behavior. The older compiler's generated regression executable timed out; the corrected compiler's executable terminates with the expected result. This correction is unconditional, independent of escape optimization flags.

## Reproduce on Linux/macOS

From a clean source tree, build with `sh selfhost/bootstrap-escape.sh`. This explicitly enables precise roots, root liveness, stack boxes, scalar replacement, and interprocedural escape, disables neither native types nor native optimization, and clears common GC-stress and runtime overrides before compiler execution. The ordinary `sh selfhost/bootstrap.sh` remains available for the default opt-out configuration. Build time varies by platform; phase traces are included in the opt-in wrapper to expose large-source IR generation time.

Run `sh scripts/test/test-interprocedural-escape.sh` after bootstrap. It includes nested-loop tests, the 26-execution escape matrix per compiler, computed-mutation regression, the equivalent-work benchmark, and a fresh Go regression suite. The differential tests strip inherited `TJ_*` variables and explicitly select optimizer, root, GC-stress, fiber/pthread, TLAB and relevant parallel-GC settings. For the sanitizer tests use the following explicit profile:

```sh
export TJ_DISABLE_NATIVE_OPT=0 TJ_DISABLE_NATIVE_TYPES=0
export TJ_PRECISE_ROOTS=1 TJ_ROOT_LIVENESS=1 TJ_STACK_BOXES=1 TJ_SCALAR_REPLACE=1
export TJ_INTERPROCEDURAL_ESCAPE=1
export TJ_UNIFIED_RUNTIME=0
export TJ_SANITIZER_FIXTURES='native_escape_summary_test native_nested_loop_control_test native_array_mutation_test'
sh scripts/test/test-native-sanitizers.sh asan ./tjc ./tjc-stage2-rebuilt
sh scripts/test/test-native-sanitizers.sh tsan ./tjc ./tjc-stage2-rebuilt
```

Run the broader native sanitizer/runtime/network suites separately before treating this preview as a release. A focused sanitizer pass is not a proof of universal memory safety. New verification logs use `escape-summary-` (development) and `escape-fixed-` (corrected revision) prefixes; the other logs are historical, inherited from the computed-mutation baseline. Failed preliminary attempts are retained and labeled rather than erased.


<a id="compiler-history-phase4-call-optimization-preview"></a>

## Historical note: PHASE4_CALL_OPTIMIZATION_PREVIEW

# Phase 4 call optimization preview (4.7–4.10)

Based on Recursive Effects Revision 2. The native runtime and embedded runtime
are unchanged. Both compiler implementations rewrite verified structured IR
before LLVM emission: `internal/tj/ir/call_opt.go` and
`selfhost/ir/call_opt.tj`.

## Implemented scope

* Constant propagation evaluates whole direct scalar calls when their return
  value is known. Two bounded template-discovery rounds enable short acyclic
  call chains. Exact integer/bool evaluation is intentionally limited to
  operands between -1,000,000 and 1,000,000; larger values and floating-point
  arithmetic are left to LLVM. No division or remainder is evaluated by this pass.
* Constant-argument specialization substitutes known arguments into a private
  call-site copy of the callee's scalar instructions and folds known expressions.
  It does not create reusable out-of-line specialized symbols or change the ABI.
* Ordinary inlining accepts a verified straight-line scalar template with at
  most four instructions. Specialization or whole-call evaluation can use a
  template of up to twelve instructions. A caller has a 48-site-instruction
  budget (template size plus one per expanded call, including the poll).
* After call rewriting, existing private-array scalar replacement runs again.
  This can eliminate the array and scalar boxes when its formerly dynamic
  index becomes a compile-time constant across a call boundary. Recursive
  scalar stack-box promotion from the previous revision remains available.

A template has scalar parameters and a scalar result, a single return block,
no memory access, no unresolved direct calls, and only audited arithmetic,
comparisons, constants or retained safepoints. Cyclic call groups cannot seed
an eligible template. Dynamic calls, managed arguments, branches inside
callees, division/remainder and opaque effects remain on existing paths.
Argument expressions are not reordered or discarded; every eliminated direct
call retains a GC poll, including transitive polls from templates. SSA aliases
are resolved and definitions are renumbered deterministically, with phi edges
preserved. The rewritten graph is verified; rejection returns the original
graph. Diagnostic effect summaries are collected from the original verified
body so enabling their report does not change native output.

## Controls

Explicit `-O3` enables all three passes; `-O0`, `-O1`, `-O2` and `-Os` do
not. Explicit optimization profiles ignore individual environment overrides.
For no-profile diagnostic comparisons, set `TJ_STRUCTURED_IR=1` and use
`TJ_CALL_CONSTANTS`, `TJ_CALL_SPECIALIZE`, `TJ_CALL_INLINE` independently.
Set `TJ_SCALAR_REPLACE=1` for the post-call private-array fold.

## Validation commands

```
time sh selfhost/bootstrap.sh -O3
python3 tests/native_call_opt.py ./tjc ./tjc-stage2-rebuilt
sh scripts/test/test-architecture.sh
```

The architecture script includes the new fixture and equivalent-work benchmark.

```
(
 export TJ_STRUCTURED_IR=1 TJ_PRECISE_ROOTS=1 TJ_ROOT_LIVENESS=1
 export TJ_STACK_BOXES=1 TJ_SCALAR_REPLACE=1 TJ_INTERPROCEDURAL_ESCAPE=1
 export TJ_CALL_CONSTANTS=1 TJ_CALL_SPECIALIZE=1 TJ_CALL_INLINE=1
 export TJ_SANITIZER_FIXTURES=native_call_opt_test
 sh scripts/test/test-native-sanitizers.sh asan && sh scripts/test/test-native-sanitizers.sh tsan
)
```

## Linux validation for this revision

Stage 0 and a fresh native Stage 1 built successfully; the source checker
passed. New IR and runtime differential: 84 executions passed, including
spawn/join, GC stress, independent flags, profile precedence, constant calls,
partial evaluation, transitive calls and polls, phi remapping, recursion,
observable effects, trapping-operation fallback and a budget exhaustion case.
Focused ASan/UBSan and TSan: six executions each passed. Full Go suite passed.
Existing profile, managed Phase 2/3 (360 executions), recursive escape (52),
structured effects (60), typed-index fallback (20), division, nested-loop and
private-array tests passed across Stage 0 and Stage 1. The architecture run was
split after a tool timeout; the interrupted effects matrix was rerun separately.
The new equivalent-work benchmark produced checksum 27964760 in every run.
Stage 2 IR generation timed out in this environment after load/parse and check;
Stage 2 byte-for-byte reproducibility and macOS validation remain pending.

## Remaining scope

This is a bounded optimization preview, not general SCCP over arbitrary CFGs,
not reusable specialized-function cloning, and not interprocedural elimination
of arbitrary managed or `any` boxes. The existing effect summaries remain
conservative and diagnostic-only; this pass uses its own verified scalar
eligibility rules. General object/collection escape analysis and allocation
elimination remain further work. Bootstrap performance also requires fresh
measurement; the template discovery prepass adds compiler work.


<a id="compiler-history-phase4-extended-call-optimization"></a>

## Historical note: PHASE4_EXTENDED_CALL_OPTIMIZATION

# Phase 4 extended call optimization (4.11–4.20)

Based on the macOS-validated Phase 4 Call Optimization Preview. Both the Go
bootstrap compiler and the native TJ compiler use the same structured-IR
optimization rules. The independent C runtime, embedded runtime, GC, native
scheduler and networking sources are unchanged.

## Implemented passes

* **4.11–4.12:** reusable specialized versions of verified, forward-edge,
  scalar multi-block functions. A deterministic module-local cache keys on
  the original function and ordered constant argument positions/values.
  Negative results are cached too. A clone must remove at least one block.
  A maximum of four accepted clones per function and 64 per module limits
  code growth. Names are reserved against all original user functions,
  including fallback functions. The original ABI is retained (constant
  arguments are still evaluated and passed); no new external runtime ABI.
* **4.13, 4.16:** multi-block inlining of pure, nonrecursive, forward-edge
  scalar CFGs with at most eight blocks and 48 value IDs. The caller is split
  around the call, callee SSA values/blocks remapped, return edges joined with
  a phi, and the post-call GC poll preserved. The adaptive cost includes
  callee instructions and blocks; a larger caller receives a smaller budget.
  Each invocation of the pass accepts at most three expansions and no more
  than 32 result blocks. Constant-only expansion runs separately before
  general inlining; the existing straight-line budget is unchanged.
* **4.14–4.15:** sparse conditional constant propagation over executable
  CFG edges. A consumer-block use index and deduplicated worklist propagate
  bottom/constant/overdefined states, including loop-carried phi inputs.
  New edges wake successor phis. Unreachable blocks and incoming phi edges
  are removed; reachable effects and safepoints remain. The pass uses the
  existing exact small integer/bool folder, retains floats and unsupported
  operations, and falls back on a 4096-visit limit or failed verification.
  Current scope commits rewrites when a branch/edge is eliminated; it does
  not perform general algebraic or path-sensitive simplification. For
  example, an unknown `flag || true` may still retain its phi/branch.
* **4.17:** a proven single acyclic CFG path can be flattened, resolving
  single-predecessor phis, before the private-array scalar replacement pass.
  Constant index calls with internal branches can now eliminate local array
  allocations and their boxes. This is not arbitrary managed-object escape
  analysis or stack allocation; those remain Phase 5 work.
* **4.18:** successful and rejected scalar structured candidate construction
  is cached and reused by the emission pass; redundant SCCP invocations are
  avoided when CFG expansion has not happened. Functions lacking constants
  or conditional branches bypass SCCP; unrelated callers skip clone creation.
  The cache removes repeated lowering work, but net whole-compiler speedup
  must be measured and is not guaranteed.

All transformations operate on already verified structured IR, create fresh
instructions or copy operands, and fall back if the resulting graph fails
verification. The source program's original effect summaries remain
unmodified. Unknown calls, recursion, loops inside candidate callees, memory
operations and possibly trapping division/remainder are excluded from the
new clone and CFG-inline candidate set. The existing reference generator
remains the fallback when structured lowering cannot represent a function.

## Controls and verification

The existing profiles and independent no-profile controls remain unchanged:
`TJ_CALL_CONSTANTS`, `TJ_CALL_SPECIALIZE`, `TJ_CALL_INLINE`; enable
`TJ_STRUCTURED_IR=1` and `TJ_SCALAR_REPLACE=1` for diagnostic comparisons.
`-O3` enables the three call passes; the other explicit profiles ignore
individual overrides.

```
time sh selfhost/bootstrap.sh -O3
python3 tests/native_cfg_call_opt.py ./tjc ./tjc-stage2-rebuilt
sh scripts/test/test-architecture.sh
```

The new matrix checks 10 configurations per compiler, three task profiles
and two forced-GC intervals. It checks native IR and runtime outputs, clone
reuse and caps, collision avoidance, dynamic CFG inlining, dead calls,
trap fallback, cross-call array elimination and spawned tasks. Go unit tests
exercise equal phi constants, loop backedge invalidation, graph immutability,
cloning and continuation phis.

```
(
 export TJ_STRUCTURED_IR=1 TJ_PRECISE_ROOTS=1 TJ_ROOT_LIVENESS=1
 export TJ_STACK_BOXES=1 TJ_SCALAR_REPLACE=1 TJ_INTERPROCEDURAL_ESCAPE=1
 export TJ_CALL_CONSTANTS=1 TJ_CALL_SPECIALIZE=1 TJ_CALL_INLINE=1
 export TJ_SANITIZER_FIXTURES="native_cfg_call_test native_call_opt_test"
 sh scripts/test/test-native-sanitizers.sh asan && sh scripts/test/test-native-sanitizers.sh tsan
)
```

`bench/native_cfg_call_opt_bench.py` alternates enabled and disabled flags,
checks identical work against an independently calculated checksum
(126273959 for 100000 iterations), asserts IR properties, and reports median
emission and execution time, IR size and executable size. The benchmark is
an allocation-heavy targeted fixture, not a general language performance
claim. `scripts/test/test-architecture.sh` includes the new regression and benchmark.

The generated stress corpus (`tests/native_cfg_call_stress.py`) exercises 40
branch-heavy callees, the 64-clone module cap, negative and positive inputs,
constant and dynamic call sites, multiple GC/task configurations, and
repeatable LLVM output. It runs as part of the architecture suite.

To compare compiler emission cost on an identical straight-line corpus with
320 typed functions and 320 direct call sites (not a full compiler bootstrap):

```
python3 bench/native_cfg_compiler_overhead.py /path/to/previous/tjc-stage1 ./tjc-stage2-rebuilt
```

The comparison alternates compiler revisions and measures median emission
wall time over five trials. It reports per-revision determinism and whether
IR hashes match. This benchmark is not an ablation isolating the cache; it
measures the net change for the generated corpus.

## Linux validation of this revision

The complete `-O3` Stage 0 → Stage 1 → Stage 2 bootstrap passed, including
byte-identical Stage 2/rebuilt LLVM IR and byte-identical Linux executables,
24 valid generated conformance programs plus invalid cases, CLI compatibility,
print/println behavior, imports and nested-loop GC tests. The measured bootstrap log records 4:55.44 wall time (with concurrent
validation activity), not a comparative speed claim.

The architecture suite passed with Stage 0 and Stage 1 together and with
Stage 2 separately. Across all three compilers, the extended CFG matrix
passed 180 executions, the earlier call optimization matrix 126, the managed
Phase 2/3 matrix 540, structured profiles 90, escape summaries 78, effects
90 and typed-index fallback 30. The generated CFG stress test passed 24
executions (64-clone cap and repeatable emission). Focused ASan/UBSan and TSan
passed 18 executions each across the three compilers and two fixtures.
The complete Go suite passed. All equivalent-work benchmarks passed.

The earlier revision's Stage 1 median emission time on the 320-function
straight-line comparison corpus was 1338.401 ms, versus 803.002 ms for the
new Stage 1, with identical IR. Stage 0 medians were 18.529 and 17.410 ms.
These measurements overlapped the bootstrap and are preliminary. The new
100000-iteration CFG benchmark's independently verified checksum was
126273959. Full bootstrap performance must be remeasured on the same machine
and workload; this revision adds new compiler code and analysis work.

Subsequent macOS validation of this extended revision passed (full Stage 2 self-rebuild, byte-identical LLVM IR, normalized Mach-O binaries, architecture and focused sanitizer suites). See [Optimization roadmap](docs/COMPILER.md) for the conservative Phase 4 limits carried into remaining phases.


<a id="compiler-history-phase4-recursive-effects-preview"></a>

## Historical note: PHASE4_RECURSIVE_EFFECTS_PREVIEW

# Phase 4 recursive escape and typed effects preview

This revision extends the previously validated worklist preview.

## Active scalar-box promotion

The LLVM compatibility escape proof starts with eligible candidates and removes
failed proofs until the reverse dependency worklist stabilizes. Each proof can
be revoked at most once; no speculative proof is consumed before convergence.
Safe self-recursive and mutually recursive functions can now accept promoted
reference-free scalar boxes. A retained, returned, published or otherwise
unrecognized alias invalidates its proof and dependent callers.

Local aliases can be followed through private pointer slots with exactly one
store, one allocation, and only recognized loads. Reassigned slots, escaped
slot addresses, duplicate aliases and analysis-limit violations fail closed.
The existing audited runtime consumer whitelist and size limits are retained.
This is not permission to place reference-containing objects on the stack.

## Typed structured IR analysis (steps 4.1–4.6)

The Go and TJ implementations analyze verified structured bodies with matching
signatures. They index direct calls, compute SCCs using iterative Kosaraju,
and solve callee-first SCCs to a monotone fixed point. Missing bodies and method
or constructor calls are opaque, with conservative effects propagated to
callers. The report includes known call edges and SCC membership.

Parameter summaries describe reads and writes through that parameter, potential
heap retention, and returned reference provenance. `-` indicates the parameter
itself, a field name denotes a first-level subtree, `*` denotes ambiguity or
collection/unknown effects, and an empty return path indicates no returned
reference proven reachable through the parameter in this analysis. Returned
aliases are distinct from retention, so callers that consume an alias locally
need not inherit retention. Captured heap references and opaque calls use
wildcard effects. These summaries are not proofs that arguments are disjoint,
that external concurrent mutations cannot occur, or that object headers and
tracing can be bypassed. Field writes are subtree effects, not necessarily
replacement of the named field.

The typed pass is currently diagnostic-only (`TJ_STRUCTURED_SUMMARIES=1` with
structured lowering enabled); emitted LLVM must remain byte-identical with the
report disabled. General mutable managed aliases, exact collection elements,
method/constructor summaries, fallback-body typed summaries, and deeper field
paths remain conservative or unsupported. Scalar promotion still uses the
existing LLVM compatibility proof, now with recursion and private aliases.
The native ABI and runtime are unchanged.

## Verification

```
sh selfhost/bootstrap.sh -O3
sh scripts/test/test-architecture.sh
python3 bench/native_recursive_escape_bench.py ./tjc ./tjc-stage2-rebuilt
```

Focused typed reports:

```
TJ_STRUCTURED_SUMMARIES=1 ./tjc-stage2-rebuilt emit-ir examples/native_structured_effects_test.tj -O3 -o /tmp/effects.ll
```

Focused sanitizer tests (use a subshell so flags do not leak):

```
(
 export TJ_STRUCTURED_IR=1 TJ_PRECISE_ROOTS=1 TJ_ROOT_LIVENESS=1
 export TJ_STACK_BOXES=1 TJ_SCALAR_REPLACE=1 TJ_INTERPROCEDURAL_ESCAPE=1 TJ_UNIFIED_RUNTIME=1
 export TJ_SANITIZER_FIXTURES="native_escape_summary_test native_structured_effects_test"
 sh scripts/test/test-native-sanitizers.sh asan && sh scripts/test/test-native-sanitizers.sh tsan
)
```

New Linux checks: Stage 0 and native Stage 1 builds, Go unit tests, 52 recursive
escape executions, 60 typed effect executions, 12 ASan/UBSan and 12 TSan runs,
and equivalent-work benchmark passed. Consult the accompanying release evidence
for the exact bootstrap and regression status of this revision.


<a id="compiler-history-phase4-typed-index-fix"></a>

## Historical note: PHASE4_TYPED_INDEX_FIX

# Phase 4 typed index correction

The first recursive-effects preview lost all direct-call graph edges in the
self-hosted Stage 2 diagnostic report. A reduced graph fixture reproduced this
in the old Stage 1 and Stage 2: the missing integer map key was compared as a
boxed null instead of a typed zero. The self-hosted native type inference had
no field/index cases even though native emission supported both.

The native type inference now recognizes these expressions through value type
inference; the SCC builder also uses an explicit integer local for its visited
map lookup. The original SCC assertions remain unchanged. The new
native_typed_index_fallback regression exercises the reference path at all five
profiles with forced collection and is included in test-architecture.sh.

Linux verification before packaging: fresh Stage 1 build, all Go tests,
60 typed effects executions (Stage 0/Stage 1), and 20 typed index fallback
executions (Stage 0/Stage 1). The corrected Stage 2 bootstrap must be verified
separately; previous bootstrap success is not evidence of this correction.


<a id="compiler-history-phase4-worklist-preview"></a>

## Historical note: PHASE4_WORKLIST_PREVIEW

# Phase 4: dependency-driven escape summaries

Historical preview: superseded by [recursive escape and typed effects](#compiler-history-phase4-recursive-effects-preview).

The legacy LLVM escape proof now uses a reverse direct-call dependency index
and a worklist in both Stage 0 and the self-hosted compiler. A parameter proof
can transition from unknown to proven only once. Callers are requeued when a
callee gains a proof; there is no arbitrary eight-round cutoff. Unknown uses,
recursive cycles without an independent proof, and the existing function size
and alias limits remain conservative. The runtime and native ABI are unchanged.

The regression fixture includes a forward-declared chain of fifteen functions.
The test requires promotion at its caller when the pass is enabled and requires
heap allocation when disabled. The existing negative cases remain unchanged.

Validation for this preview: Go regression suite, native Stage 1 build, and
52 differential executions across Stage 0 and Stage 1 passed on Linux.
Stage 2 reproducibility and macOS validation are not established for this
revision. Structured-IR-native summaries, SCC analysis, recursive proofs,
field sensitivity and specialization remain future Phase 4 work.

Run `sh selfhost/bootstrap.sh -O3` followed by `sh scripts/test/test-architecture.sh`.
For the focused regression run `python3 tests/native_escape_summaries.py
./tjc ./tjc-stage2-rebuilt` (on one command line).


<a id="compiler-history-phase5-private-allocation-preview"></a>

## Historical note: PHASE5_PRIVATE_ALLOCATION_PREVIEW

# Phase 5.1–5.7: private allocation placement preview

Baseline: the validated Phase 4 Extended CFG preview. The Go bootstrap and
self-hosted compiler implement the same checked, transactional rewrite. No
native runtime, embedded runtime, GC algorithm, task scheduler, networking,
public calling ABI, or application dependency is changed.

## Scope and safety

* **5.1: typed effects for allocation decisions.** A small straight-line
  accessor candidate is checked by the typed effect analyzer. Only nonopaque,
  nonretaining candidates without returned references are admitted. The
  interpreter additionally checks each operation and concrete virtual identity.
  An analysis summary alone never licenses promotion.
* **5.2: private stack payloads.** A fixed scalar array (1–32 elements) may
  use native stack storage when a dynamic index needs memory. Stack-only IR
  handles cannot cross ABI boundaries, become managed roots, be boxed, returned,
  passed in calls, or enter managed fields/phi nodes. Lowering initializes
  all elements and a zero sentinel. Unsigned bounds checks clamp invalid indices
  to the sentinel; invalid writes preserve the sentinel at zero. This matches
  native scalar array out-of-range semantics, including negative indices.
  This is not a general stack-allocated `V` managed-object ABI.
* **5.3: structures and classes.** Local field reads/writes and nested aliases
  use virtual identities. Exact-owner simple non-inherited class initializers
  and scalar methods can be interpreted into private storage. Initializers
  are checked as assignment-only synthetic scalar templates, never emitted as
  public functions. Unsupported constructors/methods and uninitialized reads
  fall back. Scalar fields become SSA values, not boxed heap allocations.
* **5.4: aggregate replacement.** Fixed array aliases, constant-index reads
  and writes, bounded dynamic scalar indices, and integer-key maps with known
  keys (including mutation, insertion, and scalar missing-key semantics) are
  handled. Nested virtual identities are preserved. Dynamic map keys, other
  key types, and arrays needing dynamic managed-reference indexing fall back.
* **5.5: elimination and bounded sinking.** Virtual objects remain only in
  compiler analysis until they are eliminated or a scalar array is materialized
  at its first unresolved index access. This sinks stack payload initialization
  past earlier scalar-only accesses. General CFG/heap allocation sinking is not
  implemented here.
* **5.6: roots.** Eliminated objects/boxes and interpreted accessor parameter
  roots no longer appear in the caller's native root array. Polls associated
  with removed root operations and reads/writes are retained; call boundaries
  gain conservative polls. Live managed references are not arbitrarily removed.
  General interprocedural liveness-based root shortening remains future work.
* **5.7: placement.** Virtual scalar/aggregate state, stack scalar payload, and
  unchanged heap fallback are separate choices. Escape, ambiguous access, an
  unsupported body, or verifier failure abandons the entire speculative rewrite.

The current rewrite is limited to verified single-block, scalar-returning
callers with scalar parameters, at most 256 interpreted instructions and one
level of accessor expansion. It supports closed nested aggregate graphs but
not general managed objects, recursive/accessor chains or arbitrary CFGs.
Original IR is never mutated. Safe unsupported code retains heap allocation.
The optimizer is enabled at `-O3` only; legacy diagnostics can isolate it
with `TJ_STRUCTURED_IR=1 TJ_SCALAR_REPLACE=1 TJ_PRIVATE_OBJECTS=1`. Explicit
optimization profiles ignore this flag. Existing call optimization flags are
independent. No write barriers or collector generations were changed.

## Verification commands

```
time sh selfhost/bootstrap.sh -O3
python3 tests/native_private_objects.py ./tjc ./tjc-stage2-rebuilt
sh scripts/test/test-architecture.sh
(
 export TJ_STRUCTURED_IR=1 TJ_PRECISE_ROOTS=1 TJ_ROOT_LIVENESS=1
 export TJ_STACK_BOXES=1 TJ_SCALAR_REPLACE=1 TJ_INTERPROCEDURAL_ESCAPE=1
 export TJ_PRIVATE_OBJECTS=1
 export TJ_SANITIZER_FIXTURES=native_private_objects_test
 sh scripts/test/test-native-sanitizers.sh asan && sh scripts/test/test-native-sanitizers.sh tsan
)
```

`native_private_objects.py` verifies allocation removal, preserved heap
fallbacks, stack layout, call elimination, retained polls, forced collection,
three task modes, profile precedence, spawned tasks, and the native verifier's
10 negative stack-handle cases. Go tests also check graph immutability.
The Phase 2/3 matrix now explicitly expects private constant-key maps to lose
allocation/root sites at `-O3`; it retains all original runtime checks and
requires heap frames in non-eliminated cases.
The generated stress corpus covers 91 index/array-size combinations, including
INT64_MIN, INT64_MAX, mutation through aliases, the 32-element stack cap and
33/64-element heap fallback. Its independently verified checksum is 18902.

`native_private_objects_bench.py` uses 100000 iterations, alternates mode
order, holds other flags constant, verifies an independently computed checksum
(64112005), and counts allocation and pointer-store sites in the hot function.
These are static IR counts (not heap-byte or GC-event measurements). Runtime
medians are targeted application measurements, not general speed claims.

See [Optimization roadmap](docs/COMPILER.md) for remaining work and
Phase 4 limitations carried forward as explicit release milestones.


<a id="compiler-history-phase5-traced-cfg-preview"></a>

## Historical note: PHASE5_TRACED_CFG_PREVIEW

# Phase 5.11–5.15: traced frame fields and conditional materialization

Baseline: Phase 5 Private Allocation Preview (validated Linux/macOS). The Go
bootstrap compiler and the TJ self-hosted compiler have matching active typed
IR passes. The native C runtime and embedded runtime are unchanged. This is a
bounded development preview, not a general managed-stack ABI.

## Implemented scope

* **5.11 Traced stack fields.** `root.slot` reserves a typed private reference
  slot in the existing GC shadow frame. `root.store` and `root.load` access
  that slot; scalar fields use ordinary scalar allocas. No owner `V` pointer
  is formed for a fully virtual struct. The existing collector scans its
  reference slots with the same protocol as ordinary shadow roots. Every
  managed load is immediately rooted. The verifier requires an entry slot,
  exact managed type, a dominating initialized store before each load, and
  rejects stack handles at managed ABI, root, box, return and other interfaces.
  Neither arbitrary stack-resident `V` headers nor general interior pointers
  are implemented.
* **5.12 Multi-block private aggregates.** A verified struct identity used
  only as a field receiver can use split scalar and traced fields across
  branches and loops. Box allocation sites feeding only replaced stores are
  removed; scalar fields are native typed slots (LLVM may promote them to
  registers). Fixed scalar arrays of 1–32 elements defined in the entry block
  use the existing checked stack layout across branches and loops. Original
  root, field/index and call polls remain; some conservative extra polls are
  introduced. Arbitrary managed aliases, identity/opaque uses, class methods,
  maps, and dynamic managed-reference arrays are not generalized by this pass.
* **5.13 / 5.15 Conditional sinking and materialization.** If every opaque use
  of a struct occurs in one terminal return block different from the allocation
  block, the owner can stay virtual until the first such use. The compiler
  loads current scalar and managed field state, boxes only the scalar fields,
  roots each managed value, constructs the ordinary heap owner exactly once,
  and roots it before the original opaque call or return. Field accesses after
  materialization use the heap owner. Other branches need not allocate the
  owner at all. Multiple escape blocks, nonterminal escape, unsupported field
  types, or failed verification keep the original representation. No general
  path-sensitive alias joins, loop escape regions, or class materialization.
* **5.14 Root lifetime shortening.** `root.clear` clears a managed SSA value's
  existing caller shadow-root slot after its last use at eligible direct calls,
  methods/initializers, or transfers into traced reference fields. The proof
  checks the rest of the block and all reachable successor blocks for later
  uses and rejects cycles through the clearing point. Managed call results
  are rooted before clearing input roots. Caller roots remain live throughout
  callee execution. This reduces retention, not necessarily the number of
  frame slots. It is not general interprocedural safepoint/root-ownership
  transfer or global root-slot compaction.

The optimizer is transactional, with a verified heap fallback. Initial
eligibility is bounded to 48 blocks / 384 value IDs, at most eight field and
array promotion rounds, at most 16 fields per struct and 32 elements per
array. The pass is controlled by the existing `TJ_PRIVATE_OBJECTS` switch,
subject to structured IR and scalar replacement. Explicit profiles override
legacy environment flags; `-O3` enables it. Other profiles remain unchanged.

## Validation

```
time sh selfhost/bootstrap.sh -O3
sh scripts/test/test-architecture.sh
python3 tests/native_private_cfg.py ./tjc ./tjc-stage2-rebuilt
python3 tests/native_private_cfg_stress.py ./tjc ./tjc-stage2-rebuilt
python3 tests/native_traced_payload.py ./tjc ./tjc-stage2-rebuilt
python3 bench/native_private_cfg_bench.py ./tjc ./tjc-stage2-rebuilt
(
 export TJ_STRUCTURED_IR=1 TJ_PRECISE_ROOTS=1 TJ_ROOT_LIVENESS=1
 export TJ_STACK_BOXES=1 TJ_SCALAR_REPLACE=1 TJ_INTERPROCEDURAL_ESCAPE=1
 export TJ_PRIVATE_OBJECTS=1
 export TJ_SANITIZER_FIXTURES="native_private_cfg_test native_private_objects_test"
 sh scripts/test/test-native-sanitizers.sh asan && sh scripts/test/test-native-sanitizers.sh tsan
)
```

The differential fixture checks emitted IR, all five profiles, independent
on/off runs, branch/loop mutation, managed child survival under forced GC,
conditional materialization, multiple-escape heap fallback, returned alias
rooting and spawned tasks. Both the Go unit suite and native TJ IR verifier
check invalid traced slots and premature root clearing. Generated stress uses
174 independent result checks (checksum 12604), repeated IR, extreme signed
indices, managed child changes over up to 129 loop iterations, both escape
paths, and two concurrent spawned workers. The traced payload matrix
separately checks struct fields holding strings, heap arrays, and heap maps. The benchmark alternates on/off, verifies the independent checksum
51569605 for 100000 iterations, and reports actual runtime allocation requests
and cumulative requested payload bytes separately from timed trials and static
IR counts. The runtime profile is collected with one spawned task to activate
the existing parallel runtime; timings include the same task work in both
modes. Peak RSS and pause percentiles remain part of 5.10.

See [the remaining roadmap](docs/COMPILER.md) for all carried-over
Phase 4, 5 and 6 requirements. The collector, scheduler, networking and public
native calling ABI have not changed.


<a id="compiler-history-phase6-call-optimization-preview"></a>

## Historical note: PHASE6_CALL_OPTIMIZATION_PREVIEW

# Phase 6.1–6.4: reduced specialization ABI, bounded CFG expansion and path facts

This preview extends the Phase 5 GC tuning baseline. Native runtime and its
embedded copy are unchanged; both collector modes, public calling conventions,
lightweight task scheduling and standalone native linking are retained.

## Implementation and proof boundaries

- **6.1:** A profitable scalar clone first substitutes constants and prunes
  executable edges, then compacts unused parameters and renumbers the SSA graph.
  A module-local keep-index vector rewrites every reused clone call. No operand
  computation is deleted by the signature change. Zero-parameter clones are
  legal; private clones use internal LLVM linkage. Original public signatures,
  collision avoidance and per-function/module budgets remain intact. This is
  not general dead-argument elimination across public functions.
- **6.2:** Pure clone eligibility remains unchanged. Bounded inline candidates
  may also contain scalar direct calls (including calls with observable effects
  and recursive calls) and integer division/remainder, emitted using their
  existing safe helpers. These operations are copied in order, not evaluated.
  One expansion per non-pure candidate per invocation, up to three expansions
  and the existing size budget, prevents unbounded recursive expansion. Callee
  bodies containing managed values, local frame storage, or cyclic CFGs are
  still excluded. Actual opaque effects execute through retained calls.
- **6.3:** On small acyclic CFGs, exact integer/boolean edge facts intersect at
  joins. Reused condition values, equality-to-constant, integer self identities
  and small signed bound implications simplify operations and nested branches.
  The pass uses a deterministic topological traversal and bounded exact
  constants; SCCP removes proven-dead edges afterward. No floating-point
  identity, arbitrary arithmetic reassociation, trap folding, memory-derived
  alias proof, or loop range fixed point is attempted. Cyclic graphs use the
  existing SCCP path. All rewrites are verified and fall back transactionally.
- **6.4:** Pure graphs bypass private-object passes. Field promotion avoids
  building definition tables without an eligible allocation. Path analysis
  has cheap shape rejection, sparse edge facts and bounded graph/ID counts.
  Scalar call/clone candidate caching remains in place. The expanded pass has
  its own costs; reduced speculative work is not a promise of lower compile
  time on every program. Further self-hosted compiler profiling is required.

## Tests

`sh scripts/test/test-architecture.sh` includes the Phase 6 call matrix and generated
signed comparison stress. `tests/native_phase6_calls.py` verifies IR shapes,
public and private signatures, discarded argument effects, bounds, recursion,
traps, both collectors and three task modes. The generated stress suite adds
signed 64-bit extrema, varied nested comparisons, loop fallback and mutual
recursion. `internal/tj/ir/path_constants_test.go` independently checks the
bounded implication oracle and clone compaction.

For focused sanitizer validation, enable `TJ_STRUCTURED_IR=1`,
`TJ_PRECISE_ROOTS=1`, `TJ_ROOT_LIVENESS=1`, `TJ_STACK_BOXES=1`,
`TJ_SCALAR_REPLACE=1`, `TJ_INTERPROCEDURAL_ESCAPE=1`,
`TJ_CALL_CONSTANTS=1`, `TJ_CALL_SPECIALIZE=1`, `TJ_CALL_INLINE=1`, and
`TJ_PRIVATE_OBJECTS=1`, then run `TJ_SANITIZER_FIXTURES="native_phase6_calls_test
native_cfg_call_test" sh scripts/test/test-native-sanitizers.sh all` with the desired
collector mode. The existing five explicit optimization profiles still take
precedence over these no-profile environment switches.

## Controlled compiler comparison

Run `python3 bench/native_phase6_compiler_bench.py /path/to/previous/compiler
./tjc-stage2-rebuilt` on an idle machine. It compares the same mixed corpus
and full-GC environment, performs warmups and alternating trials, records
wall-clock IR emission, peak RSS, available compiler phase times, deterministic
IR hashes and native binary sizes. Both binaries must produce independently
calculated equal results under full and generational GC. Cross-revision IR
need not be byte-identical because optimizations intentionally change it.
This is not a full compiler bootstrap benchmark.

## Remaining work

Arbitrary managed callee inlining, general loop/path/range analysis, deeper
recursive SCC optimization and full compiler profiling/compile-memory tuning
remain explicit follow-ups. Phase 6 retains the GC tuning and default-mode
qualification roadmap: full-heap GC remains the default until adaptive
generational GC meets broader representative workload gates.

For a larger source comparison, after generating the canonical driver, run:

```sh
python3 bench/native_phase6_compiler_bench.py /path/to/previous/compiler \
  ./tjc-stage2-rebuilt --compiler-source selfhost/compiler_driver.tj \
  --collector generational --trials 3
```

This uses the same generated driver source for both compilers, compares each
revision's deterministic emission and peak RSS, then validates the newly
compiled drivers by compiling and executing the independent probe corpus.
The full-source trials are intentionally optional because they are expensive.


<a id="compiler-history-phase6-compact-handoff-preview"></a>

## Historical note: PHASE6_COMPACT_HANDOFF_PREVIEW

# Phase 6 compact frontend, emission and call handoff preview

This revision implements incremental work across 6.4, 6.16, 6.17, 6.11 and 6.19. The preceding A–K restart remains the compatibility baseline. No deferred language semantics are changed.

* 6.4: byte-oriented ASCII lexer, invocation-local identifier reuse, cheaper parser token consumption and conservative template preflight. Unicode and other unsupported input use the reference lexer. `TJ_COMPILER_ASCII_LEXER=0` and `TJ_COMPILER_TEMPLATE_PREFLIGHT=0` independently select reference paths. The preflight only bypasses the template passes when it can conservatively rule them out; generic expansion still runs.
* 6.16: immutable packed uint32 vectors use one nonmoving atomic allocation with inline storage when compact values are enabled. `TJ_COMPACT_VALUES=0` retains the split representation. Empty operand vectors are shared per IR function; dense packed columns replace string-keyed private-edge and root-index lookup tables. Managed token/AST/instruction records and complex semantic types remain.
* 6.17: scope template/generic scanner intermediates away from recursive descent; release candidate/proposal references before rendering; reuse unchanged blocks and root-clear planning scratch. Objects still referenced by live graphs cannot be reclaimed. This is not a general arena reset of managed compiler objects.
* 6.11: extend root handoff to dead managed parameters and unused managed results, after the entire parameter-root prologue or result-root/poll sequence. Keep roots with later uses and reject unsupported cyclic control flow. Expand bounded CFG coloring to 768 values, 64 blocks and 96 physical roots, with packed interference storage and multiword seed masks. Verification and conservative fallback remain mandatory. This is not unrestricted callee-specific safepoint or recursive interprocedural analysis.
* 6.19: compiler benchmark accepts explicit worker count (default 1) and JSON report path, records source/compiler hashes, raw trials, configuration, separate allocation profiles and verified output. Alternating timed trials finish before deterministic replay and native link/run. Compare old and new self-hosted binaries, not just seed versus self-hosted. Compiler output need not be identical across optimization revisions, but each compiler must reproduce its own output and both must produce the expected checksum.

## Qualification

Run from the source root after bootstrap:

```sh
python3 tests/native_phase6_compact_handoff.py ./tjc --selfhost ./tjc-stage2-rebuilt
python3 tests/native_phase6_packed_compiler.py ./tjc ./tjc-stage2-rebuilt
python3 tests/native_phase6_ir_qualification.py ./tjc ./tjc-stage2-rebuilt
python3 tests/native_phase6_broader_regions.py ./tjc ./tjc-stage2-rebuilt
python3 tests/native_phase6_calls.py ./tjc ./tjc-stage2-rebuilt
```

The handoff suite checks unused return and formal roots, branch reuse, 70 simultaneously live CFG roots, both schedulers and collectors under forced GC, and exact lexer/preflight differential output (including invalid inputs). The old call fixture incorrectly expected integer division/remainder by zero to return zero; it now tests the existing exception behavior. No arithmetic semantics changed.

```sh
for groups in 10 40 80; do
  python3 bench/native_phase6_compiler_bench.py /path/to/old/tjc-stage2-rebuilt ./tjc-stage2-rebuilt \
    --collector generational --nursery-bytes 33554432 --workers 1 --trials 3 \
    --groups "$groups" --pointer-corpus --profile-memory --report-json "bench-$groups.json"
done
```

Run benchmarks without other build jobs. Profile allocations separately from uninstrumented timings; use identical inputs, collectors and worker settings. RSS includes process overhead and is not the same as managed payload. A corpus speedup does not establish full self-compilation speedup. Full deterministic bootstrap, cross-platform regression and broad sanitizer qualification remain release gates.


<a id="compiler-history-phase6-compiler-epochs-preview"></a>

## Historical note: PHASE6_COMPILER_EPOCHS_PREVIEW

# Phase 6 compiler epochs and major sweep preview

Baseline: the macOS-validated Phase 6 scalability preview. All changes preserve the native compiler, independently managed runtime, public language semantics, deterministic code generation, and absence of a Go runtime dependency in native applications.

## Implementation and scope

- **6.16:** AST nodes retain source line and column directly instead of retaining a lexer Token object and its text/kind. The opt-in compact parser shares immutable empty child/parameter vectors per module and canonicalizes type spellings via a module-local, one-based type ID table. Mutable builders are never replaced by shared sentinels. Existing checker and IR interfaces continue accepting string type spellings. This is not a complete integer-ID AST or an unboxed type graph.
- **6.17:** opt-in compiler-only bump-region allocation during both frontend and worker execution, using existing managed slab backing. Collection closes the allocating thread's current region epoch; task unregister retires worker regions. The collector batches references to reclaimed slabs; a region is freed only after its last live allocation and allocator reference are gone. No blind reset of regions containing escaped/live values; no full lifetime inference or unmanaged AST arena.
- **6.18:** opt-in early scalar and managed specialization/accessor candidate lowering on independent, bounded jobs, with the frozen signature registry shared read-only and worker-local result vectors. Every wave is joined before the coordinator publishes candidates in original source order. The existing deterministic clone registration and later optimization/rendering remain. No concurrent global signature/clone mutation. Existing RSS-based admission may decline parallelism.
- **6.14:** opt-in sharded serial-frontend allocation (groups of 256 allocations distributed over 64 independent heap lists). Major sweep may use the persistent collector pool before the compiler activates parallel mutators. Existing atomic nursery/global counters and per-shard ownership keep list changes independent. Parallel transition reconstructs exact per-shard live accounting before starting workers. Minor collection before transition remains serial. Ordinary applications keep the previous GC policy; already-parallel mutators continue using the existing parallel sweep path.

## Switches (compiler process)

```
TJ_COMPILER_COMPACT_AST=1
TJ_COMPILER_ARENAS=1
TJ_COMPILER_EARLY_PLAN=1
TJ_COMPILER_PARALLEL_SWEEP=1
```

All four default to off in this preview. `TJ_DISABLE_TLAB=1` still overrides arena storage. The AST source-coordinate representation is unconditional and internal. `TJ_COMPILER_WORKERS=auto` or an explicit count controls compilation workers. `TJ_GC_WORKERS=auto` or an explicit count controls GC marking/sweeping; the normal parallel-size threshold still applies. `TJ_COMPILER_MEMORY_BUDGET_MB` is an admission guide, not a hard memory cap. The full collector and serial compilation remain reference defaults until final qualification. Arena and sweep choices are workload-sensitive; do not assume that all flags together are fastest or use least memory.

## Local qualification

Go tests passed; native Stage 1 rebuilt after source-coordinate migration. The final Stage 1 compiler passed the focused epoch matrix (24 deterministic emissions across -O0/-O3/-Os, 6 native stress executions), including checks that both early candidate passes actually use multiple workers on the synthetic corpus. Runtime epoch/transition unit matrix passed 8 configurations; combined generational arena/sweep case passed ASan/UBSan. The final Stage 1 build also passed the 36-emission worker matrix and 120-execution call differential. The combined arena/sweep transition unit passed ThreadSanitizer. Full macOS and final release/sanitizer qualification remain required.

## Benchmark methodology

`bench/native_phase6_epoch_bench.py` compares individual switches and their combination using the same native compiler binary, warmed runs, rotated trial order, exact LLVM IR hash, and equivalent native checksum. The collector side compares serial-frontend reference marking/sweeping against distributed allocation and parallel major sweep with the same four marking workers and workload, including retained, mixed and transient graphs. It checks allocation requests/bytes, collection counts, and checksums. This is a synthetic workload, not proof of full compiler speed or worst-case pauses.

Preliminary Linux benchmark (3 trials, 32 groups, four admitted compiler workers, 96,000 retained objects, four GC marking workers; intermediate native build immediately before direct source-coordinate migration):

| Compiler mode | Median ms | Peak RSS KiB |
|---|---:|---:|
| Reference | 285.025 | 157588 |
| Compact | 272.816 | 157904 |
| Arena | 207.938 | 183104 |
| Planning | 275.107 | 142136 |
| Sweep | 296.933 | 157604 |
| Combined | 230.547 | 177372 |

Identical emitted IR hash and checksum 1184. Arena and combined modes trade memory for time. Planning reduced RSS in this synthetic run.

| Major GC p95 (ms) | Reference | Sweep | Arena | Combined |
|---|---:|---:|---:|---:|
| Retained | 3.593 | 2.679 | 2.913 | 2.307 |
| Mixed | 54.257 | 41.085 | 6.717 | 4.510 |
| Transient | 0.314 | 0.469 | 0.332 | 0.332 |

Same allocation requests/bytes, collections and checksum. Results are preliminary and workload-sensitive; no general latency or memory improvement is claimed. The GC benchmark's RSS high-water readings were identical across modes, so no GC RSS comparison is inferred from them.

Recommended tests:

```
time env TJ_COMPILER_WORKERS=auto TJ_GC_MODE=generational TJ_GC_NURSERY_BYTES=33554432 sh selfhost/bootstrap.sh -O3
python3 tests/native_phase6_compiler_epochs.py ./tjc-stage2-rebuilt
python3 bench/native_phase6_epoch_bench.py ./tjc-stage2-rebuilt --trials 5 --workers 4 --gc-workers 4 --stable 96000
sh scripts/test/test-architecture.sh
```

Then run the optional compact/planning/sweep self-host configuration separately. Arena storage is intentionally excluded from this initial full-bootstrap suggestion because it may increase peak RSS:

```
time env TJ_COMPILER_COMPACT_AST=1 TJ_COMPILER_EARLY_PLAN=1 TJ_COMPILER_PARALLEL_SWEEP=1 TJ_COMPILER_WORKERS=auto TJ_GC_MODE=generational TJ_GC_NURSERY_BYTES=33554432 sh selfhost/bootstrap.sh -O3
```

Remaining: complete dense integer-index AST and canonical numeric type IDs throughout checking/lowering, liveness-proven whole-phase arena release, parallel clone proposal construction and global scheduling improvements, automatic workload-sensitive sweep selection, wider sanitizer and real-program validation. Deferred language issues remain unchanged in docs/LANGUAGE_SPEC.md.


<a id="compiler-history-phase6-escape-regions-preview"></a>

## Historical note: PHASE6_ESCAPE_REGIONS_PREVIEW

# Phase 6.9–6.13: managed allocation and GC proof expansion

This is an incremental preview, not completion of general escape analysis. Both the Go bootstrap compiler and TJ-native self-hosted compiler contain the new transformations. Existing language semantics, GC defaults, and native standalone ABI are preserved.

- **6.9 / 6.10:** Fixed private arrays of managed values with 1–32 elements and provably constant in-range indices are represented by independent GC-scanned shadow slots. Dynamic indices, aliases that cannot be proven, escape/publication, and unsupported IR retain heap representation. Arbitrary aggregate layouts and interior pointers are not implemented.
- **6.11:** A root with one proven clear may reuse a physical slot across a contiguous unconditional single-entry CFG chain. Unbalanced lifetimes and traced address slots remain dedicated. General interference coloring and callee-specific safepoint analysis remain.
- **6.12:** Materialize virtual entry objects at each mutually exclusive terminal escape block, creating distinct verified SSA definitions. Nonescaping paths need not allocate. Escapes in nonterminal blocks and general region/loop/alias analysis remain conservative.
- **6.13:** Identical field writes to a private entry object can be removed across CFG paths if every use proves no prior publication or differing edge. Polls are retained. Any potentially different write or unsupported alias/publication disqualifies the proof; no generation assumption is used.

## Validation

Linux local validation: Go tests passed; Stage 1 native compiler rebuilt; private CFG suite 84 executions and traced verifier negative cases passed; escape-region matrix 24 executions and static barrier suite 24 executions passed. This does not qualify a complete rebuilt Stage 2 or macOS release. No speedup is claimed without equivalent-work benchmarks.

```sh
sh selfhost/bootstrap.sh -O3
python3 tests/native_phase6_escape_regions.py ./tjc ./tjc-stage2-rebuilt
python3 tests/native_private_cfg.py ./tjc ./tjc-stage2-rebuilt
python3 tests/native_gc_static_barriers.py ./tjc ./tjc-stage2-rebuilt
python3 tests/native_phase6_resource.py ./tjc ./tjc-stage2-rebuilt
```

The source includes preceding parallel/resource preview changes; serial compilation and full GC remain default until separately qualified. See docs/LANGUAGE_SPEC.md for deferred language issues.


<a id="compiler-history-phase6-generic-functions-preview"></a>

## Historical note: PHASE6_GENERIC_FUNCTIONS_PREVIEW

# Phase 6 generic functions preview

This revision builds on Generic Sessions. Phase 6 remains open; performance optimization work remains paused.

- Both native frontends specialize explicit user generic templates across imports. A 256-instance budget limits template expansion. No inference, constraints, or general generic methods yet.
- Two-result signatures and `let`/`var` destructuring lower to managed pairs; returns through finally retain the pair. No general N-ary tuple or assignment destructuring yet.
- Unary non-void `Callable[A,R]`, `fnref[A,R]` and `bind[C,A,R]` lower to typed managed wrappers. Captures are explicit environments, not implicit lexical capture. `lib/functional.tj` demonstrates generic result/option mapping.
- Nested aggregate declarations, typed literals, constructors and runtime field access are checked more strictly. Indirect-call error propagation is conservative. Full aggregate erasure and exception audits remain open.
- The download engine materializes block slots only on first write; absent reads use a shared empty sentinel that must not be mutated. TCP slots remain allocated after use. Rarest-first selection returns typed coordinates rather than a packed string.
- Standalone native applications still use TJ's C runtime and GC. The VM remains a frozen validation tool.

## Qualification commands

After bootstrap, run `python3 tests/native_generic_functions.py ./tjc ./tjc-stage2-rebuilt`, `python3 tests/check_source_tree.py ./tjc ./tjc-stage2-rebuilt`, `go test ./...`, `sh test.sh`, `sh scripts/test/test-architecture.sh`, `sh scripts/test/test-language-runtime.sh`, `sh scripts/test/test-network-regression.sh`, and `sh scripts/test/test-native-sanitizers.sh`.

The new suite checks 25 negative programs, cross-module canonical specialization, and ten native executions across five profiles and two GC modes per compiler, with GC stress at every allocation. Local Stage 0 and Stage 1 passed those checks. Full final bootstrap, architecture, network and sanitizer qualification are separate gates. A single Linux 128 MiB integration comparison observed 42.6 MiB peak RSS before and 14.0 MiB after lazy block allocation; both verified 512 pieces and exact SHA-256. These are sampled observations, not a statistically controlled timing or macOS claim.


<a id="compiler-history-phase6-generic-sessions-preview"></a>

## Historical note: PHASE6_GENERIC_SESSIONS_PREVIEW

# Phase 6 language correctness: generic sessions preview

Phase 6 is open; optimization work remains paused. This revision starts from the
Typed Results HTTPS fix. Standalone native programs continue to use TJ's own C
runtime, garbage collector and scheduler. The Go VM remains a frozen test tool.

## A: network state

* `BlockRequest`, `BlockSlot` and typed maps hold sparse ownership, duplicate
  requests, ticks, received state, sources and pending cancellation records.
  Peer reputation and retired-request indexes still use dynamic sparse maps.
* `PeerSession` owns connection and handshake state, descriptors, binary input
  and output queues, PEX state, message counters and queued event fields. The
  client persists session references in a typed array, rather than serializing
  and restoring individual values. Peer wire decoders still return maps.
* `TrackerBatch` and `TrackerJob` contain the asynchronous tracker coordinator
  and individual job fields. Tracker protocol results remain maps.
* All in-tree callers of these interfaces use the new representations.

## B: numbers and native error edges

`toInt` and `parseInt` consume a complete signed ASCII decimal string or throw.
`mapInt` accepts integer values or checked decimal strings, and throws on
absence, type mismatch, malformed data and overflow. Optional values use
explicit `mapGet` defaults. Host/port and status parsing use a deliberately
named `btDecimalOrInvalid` helper that returns -1 on malformed input. Native
integer arithmetic retains its specified wraparound policy, including the
existing division/remainder-by-zero rule (not addressed here).

`runtime/native_abi_effects.json` and `runtime/builtins.json` feed the generated
fallibility classification. Unclassified calls remain conservatively fallible.
Both compilers use generated metadata for native error-edge insertion. This is
not an exhaustive formal effect or memory-model proof.

## C: generic results and optional values

`Result[T,E]` and `Option[T]` are closed, explicitly instantiated built-in generic
sum families. They lower to the existing nominal enum machinery, with canonical
names derived from argument types. `T?` is syntax for `Option[T]`. The language
requires explicit constructors and exhaustive match; neither raw null nor an
implicit value-to-option conversion is introduced. User-defined generic
functions/types, constraints, inference and propagation expressions are deferred.
Torrent parsing returns `Result[Torrent,TorrentError]`, and download operations
return `Result[DownloadReport,DownloadFailure]`. Concrete duplicate result enums
are removed. The existing VM is not a qualification target for generic features.

## Qualification

Run `python3 tests/native_generic_results.py ./tjc ./tjc-stage2-rebuilt` plus
`tests/native_typed_results.py`, `tests/check_source_tree.py`, the architecture,
language/runtime, networking and sanitizer suites. The new generic fixture is
included in both architecture and focused sanitizer runners. Cross-module
canonical instances, nested sums, missing variant rejection, wrong payload
rejection and scalar map conversion errors through nested calls/finally are
covered. A full final release qualification is required on each platform.


<a id="compiler-history-phase6-indexed-epochs-preview"></a>

## Historical note: PHASE6_INDEXED_EPOCHS_PREVIEW

# Phase 6 indexed AST, numeric source types, and arena retirement preview

Baseline: compiler epochs preview validated on macOS. Native TJ applications retain the independent TJ runtime. No deferred public language fixes are included.

## Scope

- 6.16: the native parser, checker, module loader and LLVM/structured IR lowering now use integer AST handles into a compilation-local column store. ID zero is a missing-node sentinel; ID one is a read-only synthetic `self`. Child and alternative vectors contain IDs. Worker batches share the AST; the fallback struct-literal renderer sorts a private ID vector. Source locations remain direct coordinates. The AST store is not an unboxed C array; columns use ordinary TJ managed arrays and retain the graph until emission completes. The Go seed compiler deliberately retains its independent AST implementation for parity testing.
- 6.16: the source type pool now spans modules. Parameters/fields, declaration/return types and class parent references store numeric IDs. Arrays and maps use numeric child keys when compact parsing is enabled. Existing checker expression inference, symbol tables, and structured IR interfaces still use canonical type spellings. This is not a complete numeric semantic type system.
- 6.17: after parsing and checking, the compiler explicitly retires its current allocation slab. Optional major collection at those boundaries is allowed only in a quiescent serial frontend, with live roots preserved. After emission and joined workers, the driver drops AST/type-store columns, making the graph eligible for ordinary GC. Slabs are freed only after their last live allocation and allocator reference are gone. This is a proven end-of-use boundary, not arbitrary whole-phase reset or a guarantee that all slab bytes are returned to the OS. Compiler slab capacity defaults to 8 KiB when arena mode is enabled; selectable 4–32 KiB. The ordinary runtime retains its existing slab size.
- 6.18: optional bounded specialization proposals are constructed and ABI-compacted in the existing planning worker batches. The coordinator rechecks clone-cache membership, limits and assigns names in deterministic order; missing proposals retain the reference serial construction. Dense clone remapping arrays avoid repeated map lookups. This reduces shared mutation; no lock-free shared heap or unrestricted concurrent optimizer is claimed.
- 6.14: opt-in auto major sweep independently limits fanout by object count, occupied shards and marking-worker ceiling. With default threshold 32768 objects, small heaps use one sweeper, then up to two, four or eight (at 1x, 4x and 8x threshold), subject to limits. Reference modes 0/1 are retained; serial minor sweep stays serial. This is a workload-size heuristic, not a guarantee of lower latency.

## Configuration

```
TJ_COMPILER_COMPACT_AST=1
TJ_COMPILER_EARLY_PLAN=1
TJ_COMPILER_PARALLEL_CLONES=1
TJ_COMPILER_PARALLEL_SWEEP=auto
TJ_COMPILER_WORKERS=auto
TJ_GC_MODE=generational
TJ_GC_NURSERY_BYTES=33554432
```

Optional arena mode: `TJ_COMPILER_ARENAS=1 TJ_COMPILER_ARENA_KIB=8 TJ_COMPILER_EPOCH_COLLECT=1`. `TJ_COMPILER_EPOCH_TRACE=1` reports reserved slab bytes at phase boundaries (not process RSS). `TJ_GC_SWEEP_ADAPTIVE=1` allows explicit sweep selection overrides; `TJ_GC_SWEEP_MIN_OBJECTS` controls the auto threshold. The serial/full GC production defaults have not changed. The indexed AST and source type ID storage are unconditional within the native compiler; `TJ_COMPILER_COMPACT_AST` still selects compact parsing/interner behavior. The new parallel-clone and sweep policies are opt-in.

## Qualification

Linux native Stage 1 rebuilt. The final source-type-ID compiler passed Go tests, the indexed epoch unit matrix (6 combinations), 8 deterministic clone emissions and 2 stress runs, existing 24-emission epoch matrix and 6 native runs, 60 call-optimization runs, 18 worker-matrix emissions and 6 native runs, interface/trait composition and 5 negative cases. ASan/UBSan passed the focused runtime retirement case (generational collector, 8 KiB slabs). Focused runs do not substitute for full release qualification. A preceding indexed-AST build successfully emitted full compiler Stage 2 IR; it used approximately 916–919 MiB peak RSS in two preliminary Linux runs with other tests active. Full fixed-point validation of the final numeric-type revision is separate.

## Preliminary synthetic benchmark

Three rotated trials, 24 groups, four admitted compiler workers, same binary, exact emitted IR hash and checksum 696. Results were obtained on the indexed AST version immediately before compilation-wide source type IDs were added, while other compiler tests ran. They are not a controlled cross-revision comparison or the final compiler's performance.

| Mode | Median ms | Peak RSS KiB |
|---|---:|---:|
| reference | 240.860 | 153996 |
| arena (8 KiB) | 210.418 | 160032 |
| arena32 | 188.365 | 161728 |
| phase-retire | 157.988 | 129776 |
| clone-workers | 252.724 | 157416 |
| sweep-auto | 295.637 | 154356 |
| indexed-combined | 176.009 | 139552 |

Four GC marking workers, retained graph size 96000. Reference vs auto sweep p95 (ms): retained 3.689 vs 4.148, mixed 56.600 vs 49.105, transient 0.418 vs 0.272. The synthetic benchmark's equivalent-work assertions passed; auto sweeping did not consistently improve total collection time, and concurrent test load makes timing noisy. Retain manual overrides until qualification. Measure full compiler peak RSS as well as phase time on the target machine.

## Test commands

```
python3 tests/native_phase6_indexed_epochs.py ./tjc-stage2-rebuilt
python3 tests/native_phase6_compiler_epochs.py ./tjc-stage2-rebuilt
python3 bench/native_phase6_epoch_bench.py ./tjc-stage2-rebuilt --trials 5 --workers 4 --gc-workers 4 --stable 96000
sh scripts/test/test-architecture.sh
```

Remaining: complete numeric inference and IR type representation, packed AST columns and earlier reclamation of unreachable nodes, lifetime-proven partitioning of transient allocation graphs, broader parallel clone construction, actual contention/latency qualification, full self-rebuild, macOS and release-wide regression. The deferred language followups remain separate.


<a id="compiler-history-phase6-ir-pipeline-preview"></a>

## Historical note: PHASE6_IR_PIPELINE_PREVIEW

# Phase 6 IR pipeline preview

This revision builds on the packed compiler preview and addresses the seven very-high-priority IR pipeline items. The native compiler and native applications continue to use TJ's independent runtime. Language semantics follow-ups and production default selection are out of scope.

## Representation and lifetime

- AST child/alternate vectors are immutable little-endian uint32 snapshots, including shared empty storage. The parser/checker and structured lowering traverse packed ranges; legacy composition paths may materialize lists. This is per-list packed storage, not a single flat CSR graph.
- Expression checking uses compilation-wide numeric type IDs, including primitive arithmetic, comparison and control-flow paths. Complex type construction/validation still uses canonical spellings and compatibility adapters. Lowering and IR instruction type strings remain; the complete numeric type-system conversion is not claimed.
- Structured native IR instructions use integer opcodes. Verifier definition type, block and position columns are packed numeric buffers. Existing textual IR interfaces decode opcodes as needed; instruction objects and some types remain managed.
- `TJ_COMPILER_IR_ARENAS=1` opts into per-function renderer scratch regions. Entry and exit retire the current mutator's allocation slab reference, with safe retirement on fiber suspension. GC still traces reachable objects, including escaping results; this is not a destructive reset or a guarantee of immediate physical reclamation. The existing arena cap and TLAB fallback apply. With the default split policy the final output join takes place outside the scratch region. The new option remains off by default.
- Candidate ownership moves into render jobs; completed candidates and worker result entries are cleared as soon as ordered emission permits. Shared templates/clones remain live for their required lifetime. No forced collection per function.
- Entry allocations are buffered and joined once. Parallel marker replacement and runtime startup selection share a line scan rather than separate whole-module copies.
- The immutable frontend signature/option registry is sealed before parallel planning. Worker mutations and clone registration retain existing synchronization and deterministic ordering.

## Profiling and qualification

`TJ_COMPILER_IR_TRACE=1` logs each render wave's planning/render wall time and worker job counts/durations. This measures load imbalance, not lock acquisition time. Leave tracing off for timing comparisons.

```
python3 tests/native_phase6_ir_pipeline.py ./tjc ./tjc-stage2-rebuilt
python3 tests/native_phase6_calls.py ./tjc ./tjc-stage2-rebuilt
sh scripts/test/test-architecture.sh
```

Use `bench/native_phase6_packed_bench.py` with the packed-preview compiler and source tree, and the current compiler. `--full --trials 3 --workers auto` compares common-source compiler emission; `--ir-arenas` enables the experimental scoped regions on the new revision only. Default worker and collector qualification is separate. Do not compare a single historical bootstrap with different settings as a controlled performance experiment.

The focused matrix tests snapshot immutability, GC preservation of escaping scratch values, slab retirement, budget fallback, deterministic output and VM/native parity. Whole-function arena lifetime partitioning beyond the renderer, all-numeric IR types, fully packed instruction storage and lock-level contention measurements remain follow-ups.


<a id="compiler-history-phase6-ir-qualification-preview"></a>

## Historical note: PHASE6_IR_QUALIFICATION_PREVIEW

# Phase 6 IR qualification preview

This development revision replaces the IR pipeline preview. It preserves TJ's independent native runtime and compiler bootstrap, does not change the deferred language semantics, and leaves the production collector/worker defaults unchanged.

## Correctness repair

The previous fused LLVM text pass failed to restore exact `  ; TJ task loop poll` marker lines in task-enabled modules. A Linux common-input emission of the packed compiler source reproduced the full IR mismatch: 689 missing poll calls across 157 function bodies. Replacing only exact marker lines with `  call void @tj_gc_poll()` reproduced the packed baseline IR byte-for-byte. The corrected intermediate native compiler also emitted exactly that baseline IR. Do not globally replace substrings: literals can contain the marker text. The new regression tests assert the actual managed-loop header call, preserve the literal, and exercise GC stress.

## Implementation scope

- The checker uses numeric IDs for aggregate construction and indexing, argument/field checks, and common assignment compatibility paths. Packed kind/key/element columns in the compilation-wide type registry support these operations without repeated string decomposition. Canonical spellings and string adapters for some complex semantics remain.
- Structured IR instruction records store numeric tags for common types and immutable packed uint32 operand/predecessor vectors. Complex types use a spelling fallback; instruction records are not yet a flat packed instruction table. Invalid operand IDs are represented by a rejected sentinel rather than silently wrapped.
- Experimental `TJ_COMPILER_IR_ARENAS=1` scopes planning, candidate work and rendering scratch. GC traces escaping references; retirement is not destructive reclamation. Shared candidate/template/accessor tables are dropped before the remaining clone emission when no longer needed, and emitted clones/results are cleared. This is not a guarantee of immediate physical reclamation.
- The fused text pass skips call classification for noncall lines and preserves the safepoint transformation. No new language optimizations or default collector policies were introduced.
- `TJ_COMPILER_BALANCED_IR=1` enables bounded recursive AST weights, structured IR cost estimates, stable longest-first lane assignment, and up to two task lanes per admitted worker. Jobs are merged in source order. The default retains cost-weighted contiguous ranges. A single very large function is not split. This is coarse task balancing, not unrestricted work stealing. Benchmark the experimental schedule before default activation.
- `TJ_RUNTIME_PROFILE=1` adds observed contention/retry counts to runtime mutex, gate, object and heap-shard acquisition metrics; the existing compiler IR trace includes lane weights. Acquisition time includes uncontended paths; summed concurrent thread times are not elapsed wall time. Weak CAS retry counts can include spurious failure. Profiling adds instrumentation overhead and is off by default.

## Qualification

```
python3 tests/native_phase6_ir_qualification.py ./tjc ./tjc-stage2-rebuilt
python3 tests/native_phase6_ir_pipeline.py ./tjc ./tjc-stage2-rebuilt
sh scripts/test/test-architecture.sh
```

Compare the new compiler with the **packed compiler** (before the missing poll regression), on the same packed source tree:

```
python3 bench/native_phase6_packed_bench.py /path/to/packed/tjc-stage2-rebuilt ./tjc-stage2-rebuilt --old-source /path/to/packed --full --trials 3 --workers auto --artifacts ./ir-qualification-bench
```

The benchmark now treats invalid phase timing and cross-revision normalized IR mismatch as failures by default. It checks missing/duplicate phase records, individual and combined phase times against wall time (5 ms tolerance), and saves IR, stderr, JSON and a function-level diff when applicable. Only unused new private runtime declarations are ignored. `--allow-ir-differences` is an explicit exception for separately reviewed intentional changes, not a semantic proof. Historical invalid phase durations are not explained by this validation alone. `--balanced-ir` enables the new scheduler on the new revision only; `--ir-arenas` enables scratch regions on the new revision only. `--profile-locks` is a separate diagnostic run, not a throughput measurement.

Remaining work: all-numeric complex semantic operations, fully packed instruction columns, earlier proof-based shared graph reclamation, scalable scheduling of individual heavy functions, allocator/lock contention improvements driven by profiling, and controlled full-source performance qualification. Native apps remain independent of the Go bootstrap runtime.


<a id="compiler-history-phase6-language-core-preview"></a>

## Historical note: PHASE6_LANGUAGE_CORE_PREVIEW

# Language core preview (Phase 6 remains open)

Based on Source Tree Migration. No new optimizer defaults or Go runtime dependency for native programs.

- `for item in sequence` lowers hygienically to a scoped counted loop. It evaluates the iterable once, observes current length, uses strict indexing and creates immutable iteration bindings. Direct bytearray reads are bounds checked. Map iteration is not supported.
- `is*`/`as*` helpers check exact primitive/binary tags. `isType`/`asType` check literal concrete named structs/classes or scalar types; no unsafe aggregate casts or automatic narrowing. Cast failures throw.
- Typed `catch e: Type:` retains original thrown values, filters exact types and rethrows mismatches. Runtime built-in errors are still strings. `finally` lowers to an explicit saved exit reason, result, and exception payload, with GC-visible locals. Nested loops and nested cleanup, return evaluation, overriding exits, and task propagation are tested. One catch clause is supported; `exit()` is process termination, not unwinding. VM implements try/throw handlers for differential testing.
- Registry now covers 135 free names plus 34 receiver methods, including true casefold, and generates Go/TJ checker metadata and native declarations. Special ABI and polymorphic/variadic syntax lowering remains handwritten.
- Unicode data pinned to 15.1.0 in `runtime/unicode_data.json`, generated into the C runtime and Go VM by `scripts/bootstrap/generate-unicode.py`. `--check` verifies both; `--refresh` deliberately replaces versioned data using Python's installed Unicode data. Case conversion is locale-independent per code point (not context-sensitive normalization/casing). NUL values retained; external C-string boundaries retain rejection checks. `arg()` now guards against signed overflow. The text codec still preserves malformed byte sequences. Exhaustive external-interface/GUI checks are not complete.
- Existing collection and error examples exercise new constructs. Torrent path parsing uses native bytes decode and for-each; typed metadata uses checked casts. Tracker and web-seed URLs containing NUL are rejected/skipped before external calls. Existing raw engine metadata remains active internal representation, not a compatibility wrapper.

Qualification: `python3 tests/native_language_core.py ./tjc ./tjc-stage2-rebuilt`, `python3 tests/check_source_tree.py ./tjc ./tjc-stage2-rebuilt`, `sh test.sh`, `sh scripts/test/test-architecture.sh`, `sh scripts/test/test-language-runtime.sh`, `TJ_INDEX_TRACE=1 sh scripts/test/test-network-regression.sh`, `sh scripts/test/test-native-sanitizers.sh`. The new example is included in the focused sanitizer fixtures. The existing language safety suite tests fixed free signatures; the new suite tests receiver signatures and cleanup execution. Do not mark a new revision qualified based solely on the preceding macOS run.


<a id="compiler-history-phase6-language-safety-preview"></a>

## Historical note: PHASE6_LANGUAGE_SAFETY_PREVIEW

# Phase 6 language safety preview

Phase 6 optimization remains open and paused. This revision intentionally preserves strict indexing, not compatibility with silent null/zero reads. Native applications still link the independent C runtime. The Stage 0 VM remains a test oracle.

## Changes

- Both structured private-array renderers emit explicit bounds checks, and both private-map optimizers decline missing-key folding. Invalid array writes are errors as well. The private-object, CFG and stress fixtures now expect checked errors.
- Both LLVM emitters add pending-error control-flow edges after conservatively classified fallible calls. A local catch edge takes priority; otherwise the function releases its root/scalar frame and propagates the pending error, while native main reports it and exits nonzero. PHI predecessors are repaired when blocks split. Nested try/catch labels reserve unique IDs. This is not a new exception ABI or a general finally implementation. Conservative edges can increase emitted IR and compile cost.
- Explicit defaults replace absent message counters and optional transport/PEX state in the BitTorrent library. Required fields remain strict.
- `runtime/builtins.json` now lists 122 named free builtins; 114 fixed non-polymorphic signatures have generated checker/LLVM consumers. The generated declarations are shared; specialized, variadic, receiver and VM dispatch still require handwritten code.
- Strings use length-aware literal construction and operations including embedded U+0000 (`\\0` in a source string). Byte decoding, file text data, comparison, hashing, searching, splitting, printing and interpolation retain NUL. Targeted OS, process and network string interfaces reject embedded NUL. Raw NUL in source is invalid. General Unicode case/classification parity and full FFI/invalid UTF-8 qualification remain open.
- `tests/native_language_safety.py` exercises positive and negative generated signatures, NUL text, NUL map keys, file round trips, external boundary errors, nested propagation and task failures under three profiles and two collectors. Runtime source synchronization remains enforced.

## Qualification

Run `sh selfhost/bootstrap.sh -O3`, then `python3 tests/native_language_safety.py ./tjc ./tjc-stage2-rebuilt`, `python3 scripts/bootstrap/generate-builtins.py --check`, `go test ./...`, `sh scripts/test/test-architecture.sh`, `sh scripts/test/test-language-runtime.sh`, and `sh scripts/test/test-network-regression.sh`.

The focused safety suite passed with Stage 0 and the revised native Stage 1 compiler on Linux. Earlier intermediate builds passed the private/CFG/architecture components after fixture migration. The final full fixed-point and final full networking/architecture/sanitizer qualification must be completed independently. No performance or production default qualification is claimed.


<a id="compiler-history-phase6-memory-preview"></a>

## Historical note: PHASE6_MEMORY_PREVIEW

# Phase 6 memory and native performance preview

This revision implements bounded improvements to 6.4, 6.5, 6.6, 6.16,
6.17 and the 6.19 benchmark harness. The full-heap collector remains the
reference and default. Native programs use TJ's own C runtime and collector.

* Compiler full-heap minimum: 32 MiB rather than 128 MiB of managed payload.
  `TJ_COMPILER_GC_MIN_BYTES` overrides this compiler-specific default;
  `TJ_GC_MIN_BYTES` takes precedence. This is a collection trigger, not an RSS
  cap. The generational nursery has its own configuration.
* `TJ_COMPACT_VALUES=0` selects the old allocation layout; default 1 packs
  immutable copied strings with their value, packs fixed-struct field-name
  metadata, and avoids empty array backing allocation. Foreign-owned strings
  retain their ownership path. Pointer-bearing fields remain GC traced.
* `TJ_GC_BATCH_SERIAL_SWEEP=0` selects per-object accounting; default 1 batches
  serial sweep accounting. Parallel sweeping and remembered lists are retained.
* Both emitters use dense SSA value/type arrays, intern short literals per
  module, and emit signed division/remainder directly only for statically
  known divisors other than zero and -1. Dynamic, zero and -1 divisors retain
  the guarded runtime paths. The self-hosted emitter batches string escapes
  and releases finished IR buffers and candidate caches earlier.
* Runtime profiles report observed peak payload and object count (sampled at
  collection and exit in parallel mode, not exact process RSS). Keep separate
  untimed profile runs; timed benchmark runs should not enable profiling.

## Verification and benchmarks

```
sh scripts/test/test-architecture.sh
python3 tests/native_phase6_memory.py ./tjc ./tjc-stage2-rebuilt
python3 tests/native_phase6_scalability.py OLD ./tjc-stage2-rebuilt --groups 10 40 80 --trials 3 --profile-memory
python3 bench/native_phase6_compiler_bench.py OLD ./tjc-stage2-rebuilt --compiler-source selfhost/compiler_driver.tj --collector generational --nursery-bytes 33554432 --trials 3 --profile-memory
python3 bench/native_phase6_compiler_bench.py ./tjc-stage2-rebuilt ./tjc-stage2-rebuilt --heap-min-bytes 33554432 --ablate-storage --trials 3 --profile-memory
python3 bench/native_phase6_scalar_bench.py OLD ./tjc-stage2-rebuilt
```

`OLD` denotes the previous compiler executable. The scalar benchmark links
both outputs against the same runtime. The scalability harness checks independent
checksums, uses alternating trials and records peak process RSS. The storage
ablation disables both compact storage and batched sweep in the first run;
it does not isolate those two changes from one another. Benchmark results are
workload-specific; compare equivalent collector settings and avoid simultaneous
validation or other heavy processes for timed measurements.

Remaining work: complete compact AST/type representation, broader compiler
arena/lifetime and root-slot optimization, exact concurrent memory telemetry,
OOM-path auditing, additional runtime synchronization and GC latency tuning,
64-byte header target, deterministic parallel compiler and collector default
qualification. No change to public ABI or moving GC is introduced here.


<a id="compiler-history-phase6-packed-compiler-preview"></a>

## Historical note: PHASE6_PACKED_COMPILER_PREVIEW

# Phase 6 packed compiler preview

This revision follows the macOS-qualified indexed-epochs source. It changes native compiler internals, not public TJ language semantics. The standalone runtime remains independent of Go.

## Storage and lifetimes

- Five numeric AST columns (kind, mutability, line, column and declared type) use checked little-endian 32-bit packed bytearray builders and immutable byte snapshots. Each raw column costs four bytes per row, plus capacity and object overhead. Node handles remain integer IDs. Child/alternative lists still use managed arrays, and strings, parameters and literal payloads are still managed references.
- `compilerPackedGet` and `compilerPackedLen` have direct integer-result native lowering; other scalar paths may still box. The internal operations have Stage 0 VM implementations. The bytearray length limit and 32-bit range are checked.
- Source type IDs extend to checker symbols and return types, lowering binding IDs, and dense verifier definition types. The checker still performs some inference/compatibility on type strings and SIR instructions and signatures retain string representations. This is not a complete numeric type system.
- After checking, the compiler walks reachable AST IDs and releases payloads of unreachable rows. It then seals the AST's aggregate graph before worker publication. The sealed marker uses the otherwise unused text-length field of arrays, maps and objects. Mutation helpers reject writes to those aggregates. Mutable bytearrays are not sealed by the graph operation; the numeric columns are separately copied into immutable bytes. Sealed reads bypass per-object locks. Worker-local data and mutable objects retain their existing synchronization.
- Scope truncation drops dead checker and lowering entries and zeroes the backing slots, including capacity scanned by GC. The AST belongs to a helper whose root frame ends after emission and worker joins; only emitted text escapes. Collection still depends on GC reachability, and forced epoch collections are limited to the quiescent serial phase.
- With arenas enabled, split mode uses individually reclaimed storage for parsing and lowering and bounded scratch slabs for checking. `TJ_COMPILER_ARENA_LIMIT_MB` caps reserved compiler slab backing storage (default 64 MiB, zero disables the cap), not overall RSS. Slab budget exhaustion falls back to normal managed allocation. The old mixed lifetime policy remains available for comparison. The runtime never invalidates a live slab or performs an unchecked bulk reset.

## Controls

| Variable | Default / meaning |
|---|---|
| `TJ_COMPILER_SEAL_AST` | On; `0` disables aggregate sealing, not packed immutable column snapshots |
| `TJ_COMPILER_AST_PRUNE` | On; `0` retains unreachable AST payloads |
| `TJ_COMPILER_ARENAS` | Off; experimental compiler scratch arenas |
| `TJ_COMPILER_ARENA_SPLIT` | On when arenas enabled; `0` uses mixed allocation policy |
| `TJ_COMPILER_ARENA_LIMIT_MB` | 64 when compiler arenas enabled; `0` unlimited |
| `TJ_COMPILER_ARENA_KIB` | Existing 4–32 KiB slab option |
| `TJ_COMPILER_EPOCH_COLLECT` | Off; safe serial phase-boundary major collection, also available without arenas |

The packed AST is unconditional in the native compiler; `TJ_COMPILER_COMPACT_AST` still controls the previous parser interning and empty-vector policy. Neither the ordinary application GC nor compiler worker default is changed in this preview.

## Validation

```sh
python3 tests/native_phase6_packed_compiler.py ./tjc ./tjc-stage2-rebuilt
python3 tests/native_phase6_indexed_epochs.py ./tjc-stage2-rebuilt
python3 tests/native_phase6_compiler_epochs.py ./tjc-stage2-rebuilt
sh scripts/test/test-architecture.sh
```

Compare against a separately bootstrapped indexed-epochs tree with the same source and configuration:

```sh
python3 bench/native_phase6_packed_bench.py OLD/tjc-stage2-rebuilt ./tjc-stage2-rebuilt --old-source OLD --trials 5 --workers 1 auto
python3 bench/native_phase6_packed_bench.py OLD/tjc-stage2-rebuilt ./tjc-stage2-rebuilt --old-source OLD --full --trials 3 --workers auto
```

The full benchmark compiles the old generated compiler driver with both revisions, so it measures the same input, not two different compiler source graphs. Normalization removes only declarations for the new internal helper ABI; all executable instructions remain in the hash. Runtime checksum/smoke validation is separate. Do not infer whole-program speedup from small synthetic results. Full numeric inference/IR, packed variable-length edge lists, more precise lifetime regions, measured peak RSS/scalability and release-wide qualification remain open.


<a id="compiler-history-phase6-parallel-preview"></a>

## Historical note: PHASE6_PARALLEL_PREVIEW

# Phase 6 parallel compilation and resource preview

## Scope

The self-hosted compiler renders independent function bodies using TJ's own native
task runtime. Module-wide analysis, ordered clone registration, class-method emission,
and whole-module passes remain serial. Independent function-local planning can run in workers. Stable per-function literal namespaces and
ordered merges make output independent of job completion order. Stage 0 uses
bounded Go workers only in per-function shadow-root lowering; standalone TJ
executables and the self-hosted compiler do not depend on Go.

## Resource policy

`TJ_COMPILER_WORKERS=1` (default) selects serial compilation. `2` through `8` or
`auto` request bounded concurrency. Both compilers cap requests by CPU availability
and an estimated admission budget (`TJ_COMPILER_MEMORY_BUDGET_MB`, default 512).
The native compiler starts serially, then admits workers at its render barrier
using the measured frontend peak RSS plus 64 MiB (at least 128 MiB) and an estimate
of 128 MiB per admitted worker. Fewer than eight functions render serially. A
budget of 128 MiB forces the serial fallback. A budget of 768 MiB can admit four
workers on small modules but may admit fewer for larger modules. This is not a
hard RSS limit, and later module-wide work can exceed the estimate. Parallel
activation preserves existing roots, address index, generation lists and heap
accounting; it happens once, with no existing tasks or competing mutators.

Rendering uses bounded waves of at most four jobs per admitted worker, with contiguous cost-weighted ranges and ordered results. Measured RSS can reduce dispatch width immediately; two consecutive headroom waves can restore one worker within the original admission ceiling. Native
compiler workers default to individual allocations (no TLAB) to avoid pinning
slabs with sparse long-lived compiler nodes. `TJ_DISABLE_TLAB=0` explicitly
re-enables TLAB for experiments. Compiler fibers default to a 4 MiB virtual stack
reservation; `TJ_FIBER_STACK_BYTES` overrides it. Normal application defaults are
unchanged. Compiler GC worker count defaults to one when parallel compilation is
requested unless explicitly configured. The reference full-heap collector remains
the default for compiled applications. Generational GC remains selectable.

## Root and runtime changes

- A verified last-use pass covers managed calls and heap transfers; managed
  results are rooted before inputs are cleared. Reuse includes bounded CFG-wide interference coloring for explicitly cleared roots, with conservative same-block/chain fallbacks. Explicit traced stack slots stay dedicated;
  duplicate clears and uncertain control-flow paths do not recycle slots.
- The 64-byte header on the tested 64-bit ABI uses slab-relative offsets, compact
  index hints with a saturated address-search fallback, and nonrecycled owner IDs
  that degrade safely to shared ownership at exhaustion.
- `TJ_GC_BATCH_ROOTS=0` disables batched shadow-frame scanning. The original
  precise and conservative tracing rules are unchanged.
- `TJ_OBJECT_SHARED_READS=0` selects the old exclusive-reader object gate policy.
  Writers remain exclusive; the high bit of the lock reserves the writer while
  existing readers drain. `TJ_FIELD_HINTS=0` disables the per-object atomic field
  lookup hint, which is checked against the actual field name and preserves the
  first-match rule for duplicate field names.
- `TJ_COMPILER_WORKER_TRACE=1` prints effective render or Stage 0 root worker count;
  `TJ_PARALLEL_TRACE=1` reports actual runtime mutator and allocation overlap.

## Qualification

```sh
time env TJ_COMPILER_WORKERS=1 TJ_GC_MODE=generational TJ_GC_NURSERY_BYTES=33554432 sh selfhost/bootstrap.sh -O3
sh scripts/test/test-architecture.sh
python3 tests/native_phase6_parallel.py ./tjc ./tjc-stage2-rebuilt
sh tests/native_compiler_parallel_sanitize.sh ./tjc
python3 bench/native_compiler_parallel_bench.py ./tjc-stage2-rebuilt --workers 1 2 4 auto --budget-mb 768 --trials 3
python3 bench/native_gc_root_batch_bench.py
```

For full-source comparison, pass `--compiler-source selfhost/compiler_driver.tj`
to the parallel benchmark. On an idle machine, inspect elapsed time, peak RSS,
actual admitted worker count and IR hash. The memory budget is an estimate, not a
hard limit. Avoid large worker counts under elevated system memory pressure.
Performance is not assumed to improve with worker count. The serial path stays
the default, and adaptive generational GC remains opt-in pending qualification.


<a id="compiler-history-phase6-scalability-preview"></a>

## Historical note: PHASE6_SCALABILITY_PREVIEW

# Phase 6 broader allocation and scalability preview

Based on the macOS-validated escape-regions preview. This is a further implementation and qualification revision, not a completed release. No public language semantics or native application dependency changes. Serial compilation and the full collector remain the reference defaults pending qualification of adaptive parallel compilation and generational collection.

## Implementation

- 6.9–6.10: bounded fixed managed arrays (1–32 elements) can be promoted outside the entry block. The frame slots are declared in entry and populated at the real allocation. Unknown/dynamic accesses, unsupported aliases and escaping identity retain heap storage. Arbitrary traced layouts/interior pointers are not implemented.
- 6.11: CFG interference analysis for explicitly cleared roots (bounded by 64 roots, 384 IDs, 48 blocks); conflicting, uncleared, addressable or unproven roots remain dedicated or use the previous conservative chain strategy. Multiple terminal clears and missing-clear counterexamples are tested.
- 6.12: nonterminal escape regions can materialize independently if the virtual identity is not used in any reachable continuation; cycles/reallocation and unsupported identity flow fall back. General phi/loop identity handling is not implemented.
- 6.13: additional identical-edge proofs for fixed private arrays and objects across CFG stores; other writes, publication, aliases and unproven cases prevent removal. Safepoints remain.
- 6.14: retain the original exact-index refresh path. A fused refresh experiment regressed and was reverted. Explicit `TJ_GC_MAJOR_INDEX_EXACT=auto` is experimental: omit exact refresh on low-churn retained graphs (prior index survival at least 7/8 and fresh entries at most retained/8); stale hints use the existing exact lookup fallback. `0` and `1` retain their existing behavior. Integrity passed, but auto was slower on retained/mixed workloads in preliminary tests; not recommended as a default. Major pause improvements are not yet established.
- 6.18/6.20: native ordered contiguous cost-weighted work ranges and measured RSS dispatch adaptation. Width drops immediately under pressure and restores one worker after two consecutive headroom waves, bounded by original admission. No hard RSS cap or unrestricted parallel whole-module passes.
- 6.4/6.16/6.17: native dense verifier definition/type tables, production verification without unused use-count maps, dense clone remapping and specialization constants, reuse unchanged instructions/blocks and root scratch. Full compiler speed and compact AST/type representations remain follow-ups.

## Local Linux validation

Go test suite, native Stage 1 build, 16 broader-region, 84 private CFG, 120 call-optimization, 24 static-barrier and 8 root-stress executions passed during this revision; 36 deterministic emissions and 12 corresponding native executions passed. Native root/IR model verifiers and four compiler ThreadSanitizer configurations passed. These compiler checks used Stage 0 and Stage 1, before the final runtime-only index-policy correction. Final major-index integrity passed in six configurations (exact 0/1/auto, workers 1/4). Full Stage 2 fixed-point qualification and macOS validation remain required for the final archive.

Exploratory equivalent-work benchmark (three trials, synthetic corpus, prior and updated Stage 1, pinned CPUs while another bootstrap was running): one worker 786.478 -> 765.881 ms, RSS 95640 -> 95864 KiB; requested four/admitted three 663.639 -> 715.471 ms, RSS 200040 -> 195244 KiB. Identical IR SHA-256 and checksum 12048. These are intermediate results before the runtime-only index correction, not proof of full-compiler scaling. The fused index experiment was reverted. Preliminary exact vs auto retained-major p95 0.616 vs 1.932 ms; mixed 1.324 vs 1.621 ms. No major-pause speedup claimed.

## Qualification commands

```
time env TJ_COMPILER_WORKERS=auto TJ_GC_MODE=generational TJ_GC_NURSERY_BYTES=33554432 sh selfhost/bootstrap.sh -O3
python3 tests/native_phase6_broader_regions.py ./tjc ./tjc-stage2-rebuilt
python3 tests/native_phase6_resource.py ./tjc ./tjc-stage2-rebuilt
python3 tests/native_phase6_parallel.py ./tjc ./tjc-stage2-rebuilt
sh scripts/test/test-architecture.sh
python3 bench/native_phase6_revision_bench.py /path/to/previous/tjc-stage2-rebuilt ./tjc-stage2-rebuilt --old-source /path/to/previous/tj-src --trials 5 --workers 1 2 4 auto
```

Run the benchmark on an otherwise idle machine; optional `--new-major-index auto` compares the experimental policy against the old exact path. Compare actual admitted workers and equivalent checksums, not just requested counts. Language semantics follow-ups remain in docs/LANGUAGE_SPEC.md.


<a id="compiler-history-phase6-source-tree-migration-preview"></a>

## Historical note: PHASE6_SOURCE_TREE_MIGRATION_PREVIEW

# Phase 6 source-tree migration preview

Phase 6 remains open. This revision migrates callers to the language-safety semantics; it does not relax strict indexing, immutable bindings, or error propagation, and does not enable experimental optimization defaults. The compiler and runtime implementations are unchanged.

- Optional DHT, peer advertisement, probe and sparse cancellation entries use explicit defaults or presence tests. The download engine initializes its HTTP reservation cursor state. Required torrent metadata is validated instead of silently defaulting required fields.
- Torrent metadata, file components, and download destinations reject embedded NUL at filesystem boundaries. Unicode path components remain valid.
- The timestamp-free DHT routing record API and `.routes4`/`.routes6` migration path are removed. Current `.routes4.v2` and `.routes6.v2` timestamped records are authoritative. The compact endpoint contact cache remains supported. Old routing records must be rediscovered.
- Applications use `torrentReadResult` and the typed download API. `torrentFromBytes` and `torrentReadMetadata` provide internal map-based metadata for the engine. Obsolete hexadecimal metadata adapters and the redundant stage-2 client example are removed.
- The self-hosted LLVM smoke fixture uses a mutable declaration for a reassigned local; the embedded emitter smoke tests use serial, unsealed compilation because their runtime is already in parallel mode. The actual compiler bootstrap still tests normal compilation. The smoke driver uses the current `build ... -o ...` command.
- `tests/check_source_tree.py` checks examples, libraries, benchmarks, model fixtures and generated selfhost entry points. `scripts/test/test-network-regression.sh` continues through independent groups, aggregates failures and returns a failing exit code if any group fails. The all-groups path reuses a newly compiled client pair.

## Reproduce

```
sh selfhost/bootstrap.sh -O3
python3 tests/check_source_tree.py ./tjc ./tjc-stage2-rebuilt
sh test.sh
TJ_INDEX_TRACE=1 sh scripts/test/test-network-regression.sh
```

The VM remains for differential testing. This is not a complete language-feature or sanitizer qualification.


<a id="compiler-history-phase6-typed-results-preview"></a>

## Historical note: PHASE6_TYPED_RESULTS_PREVIEW

# Phase 6 typed-results preview

Phase 6 remains open; this is language and library correctness work, not a production optimization default change.

- Both native compilers lower payload enums and exhaustive statement matches to ordinary GC-traced nominal objects. The checker rejects incomplete/duplicate matches and malformed constructors. Qualify ambiguous match arms. Typed catches reuse nominal checking.
- `parseInt` performs checked signed decimal conversion. Bencode rejects out-of-range integers and the torrent parser checks cumulative file lengths before addition. Ordinary native integer arithmetic wraps. Existing zero-fallback conversion functions and division-by-zero behavior remain explicitly documented.
- The builtin registry has 170 entries and `throws` metadata. Registered safe primitives are generated; unknown calls remain conservatively fallible. Handwritten internal ABI exemptions remain.
- `Torrent` and `TorrentFile` replace metadata maps. `TorrentResult` and `TorrentError` replace public parse-status maps. `DownloadEngine`, `DownloadFailures`, `DownloadRates`, `DownloadProgress`, `DownloadReport`, `DownloadResult` and `DownloadError` replace the fixed-field engine and public report maps. Per-piece and file state is typed. Sparse peer and block bookkeeping, internal tracker/web-seed result maps and textual engine error state remain; no claim of a fully typed library.
- Verified data and hashes remain binary except at existing HTTP/wire and resume persistence boundaries. Resume loading uses split/join, checked parsing, and binary hash verification. Path parsing and percent encoding avoid repeated per-character concatenation.
- The VM remains for legacy differential checks. No new interpreter representation or Go runtime dependency in standalone native programs. `parseInt` has a small VM implementation so existing compiler checks can still execute.
- Generics, nullable types, first-class functions, multiple returns, closures, full effect inference, contextual Unicode iteration optimization and a formal concurrency memory model remain follow-up work. The specification defines the supported synchronization contract, not a proof of data-race freedom.

Validation: run `python3 tests/native_typed_results.py ./tjc ./tjc-stage2-rebuilt`, source-tree checks, native bootstrap, network regression, architecture and sanitizer suites. No benchmark improvement is asserted without equivalent-work measurements.


<a id="compiler-history-phase6-writer-language-preview"></a>

## Historical note: PHASE6_WRITER_LANGUAGE_PREVIEW

# Phase 6 writer gate, compiler representation and language preview

Baseline: IR qualification preview. Native applications still use TJ's C runtime and independent collector. Stage 0's `vm-run` remains a differential-test tool.

## Compiler capabilities and source syntax

Named AST-kind accessors replace raw discriminant comparisons in the checker, parser, lowering and emitter. `name` includes `self` and ordinary identifiers; it is not a separate self tag.

The packed-storage, sealing, array maintenance, arena, compiler epoch, worker-start and GC-profile builtins are compiler-private. Both checkers reject their use without `TJ_COMPILER_INTERNALS=1`. This is a source-checking capability switch, not a runtime security sandbox. Bootstrap and dedicated internal tests opt in explicitly. For manual compiler builds, set the variable for checking and compilation of compiler source. Ordinary application builds do not require it.

Both frontends support:

- `f"Name: {record.name}; {{literal braces}}"` interpolation, lowered to ordinary string operations. Non-prefixed strings are unchanged. The preview accepts nonempty single-level interpolation expressions, not nested braces or embedded double-quoted string literals.
- Trailing scalar-literal defaults on free functions (including noncapturing local helpers). Defaults are expanded at direct calls before type checking; the native ABI is unchanged. Nonliteral defaults, method defaults, arbitrary named call arguments and multiple return values are not implemented.
- Directly nested, noncapturing named helpers in free functions. Helpers are lowered to reserved deterministic names, and may call sibling helpers. They are not first-class closures. Block-local, method-local, deeper nesting and implicit capture are not supported.
- `mapInt(map[string]any, string) -> int`, a direct numeric read with the legacy native `toInt(toString(...))` conversion rules (including zero for missing/unconvertible values). Typed and directly inferred mapInt locals use the scalar path. `TJ_INFER_SCALAR_LOCALS=1` additionally enables conservative literal int/bool inference; general inferred mutable local optimization remains incomplete. As before, VM/native textual conversion edge cases need broader parity qualification.

`lib/torrent.tj` exports `TorrentReadResult` and `torrentReadResult`. `lib/bt_client.tj` exports `BTDownloadOptions`, `btDefaultDownloadOptions`, `BTDownloadResult`, and `btDownloadResult`. These are checked structs, not generic sum types. Existing dynamic protocol APIs remain compatible; missing numeric result fields become zero rather than formatted null. The CLI uses typed options/results, interpolation and a shared local telemetry function. Direct numeric reads replace conversion chains in download scheduling and client bookkeeping.

## Synchronization and IR

`TJ_COMPILER_FAST_WRITER=1` selects guarded scalar text helpers during native code generation. The runtime bypasses the global writer gate only for immutable scalar operands, and retains the conservative path for mutable aggregates. It applies when the compiler itself is built with the switch, or when building other parallel programs. Compiler-private `compilerArrayExtend` batches shallow vector appends: a provably private destination avoids writer acquisition, shared destinations preserve publication and writer synchronization, and shared sources are protected. This is not unrestricted lock-free mutation.

`TJ_COMPILER_COLUMNAR_IR=1` uses a packed rendering snapshot after structured IR verification and analysis. IDs, opcodes, type IDs, operand offsets, phi predecessors and block boundaries are packed; literals, names and terminators remain managed. The rendering snapshot does not retain the original instruction/block graph, and eligible jobs drop their optimized graph before rendering. Shared template references remain live until their consumers complete. The optimizer still uses managed instruction records. Complex type operations are partially numeric (including nominal lookup and parameter IDs); complete numeric semantics are not claimed.

`TJ_COMPILER_FINE_IR_JOBS=1` with `TJ_COMPILER_BALANCED_IR=1` permits up to four task lanes per admitted worker. This subdivides job *batches*, not a single large function. Final assembly remains ordered. The three experimental flags default off. GC and parallel compiler production defaults are unchanged.

## Validation commands

```sh
sh selfhost/bootstrap.sh -O3
python3 tests/native_phase6_writer_language.py ./tjc ./tjc-stage2-rebuilt
python3 bench/native_phase6_writer_bench.py ./tjc-stage2-rebuilt --trials 5
python3 tests/native_phase6_ir_qualification.py ./tjc ./tjc-stage2-rebuilt
sh scripts/test/test-architecture.sh
```

For experimental bootstrap use `TJ_COMPILER_FAST_WRITER=1 TJ_COMPILER_COLUMNAR_IR=1 TJ_COMPILER_BALANCED_IR=1 TJ_COMPILER_FINE_IR_JOBS=1` in the environment for the entire bootstrap. The same fast-writer code generation setting must be used for both native self-builds. Performance counts and timings are reported separately by the microbenchmark; full compiler performance needs controlled qualification on each platform. The previous roadmap's fully packed optimization graph, complete semantic type migration, broad lifetime proofs and intra-function parallelism remain open.


<a id="compiler-history-phase-ad-e-typed-protocol-tuples-preview"></a>

## Historical note: PHASE_AD_E_TYPED_PROTOCOL_TUPLES_PREVIEW

# A–E typed protocol, tuples and map snapshots preview

The native compiler, GC, scheduler, GUI and native applications are preserved. Phase 6 performance work remains paused. No Go or Python runtime
is introduced.

## Implemented

- A: HTTP/HTTPS and UDP tracker parsing, request construction, reply and
  asynchronous batch interfaces now use TrackerUrl, TrackerRequest and
  TrackerReply. Peer-wire decode returns PeerMessage rather than dynamic
  string-keyed maps. The synchronous receive path and hex fixture adapter
  share the binary decoder. Block and extension payloads remain bytes;
  the existing bitfield scheduler retains hex strings. Updated in-tree
  callers and examples; the library APIs intentionally changed.
- B: HTTP tracker URLs reject embedded NUL and malformed compact peer lists
  are rejected. Hex frame decoding rejects malformed/trailing input. HAVE
  indexes are checked against known torrent size and a maximum supported
  wire bitfield before allocation. Valid expansion uses a bounded zero-filled
  binary buffer, not repeated concatenation. A HAVE clears have-none state.
- C: reject obvious generic parameter collisions with local/parameter/field
  identifiers at template collection; preserve member names after a dot.
  Valid same-type recursion and mutual recursion have regression fixtures.
  No generic inference, constraints, methods or full hygiene guarantee.
- D: managed 2–16 component return tuples and identifier declaration or
  assignment destructuring in both frontends. Exact arity is encoded in
  compiler-reserved field names. Tuple members have ordered internal names
  to preserve evaluation order in boxed and structured lowering. Higher
  arities are not general tuple type annotations or first-class literals.
- E: mapKeys returns a shallow insertion-ordered typed key snapshot. Native
  implementation copies to a temporary native buffer under the existing map
  read guard, releases it, then allocates a GC-traced array. Direct for-in over maps is not yet available. The frozen VM
  has a matching snapshot helper; full VM/native parity is not a target.
- F: expanded generic clean-rejection tests and a new focused cross-compiler
  suite covering tuples, generics, protocol validation, map snapshots, and
  GC stress under -O0, -O3, -Os.

## Remaining

DHT/PEX state and remaining map migration, public-swarm scheduler and
throughput qualification; complete erased aggregate and native exception
boundary audits, precise effects; generic inference, constraints, methods,
module-scoped names, unused-template body checking, result propagation `?`;
first-class arbitrary-arity/void callables, lexical closures, general tuple
literals and assignment targets; namespace architecture, direct map
iteration, formal concurrency qualification and specification. Math,
web framework and Phase 6 optimization remain separate work.

## Qualification commands

```
sh selfhost/bootstrap.sh -O3
python3 tests/native_ad_e_followup.py ./tjc ./tjc-stage2-rebuilt
python3 tests/native_generic_functions.py ./tjc ./tjc-stage2-rebuilt
python3 tests/native_division_profiles.py ./tjc ./tjc-stage2-rebuilt
python3 tests/check_source_tree.py ./tjc ./tjc-stage2-rebuilt
go test ./...
sh scripts/test/test-network-regression.sh all
sh scripts/test/test-native-sanitizers.sh
```

The new fixture deliberately tests an oversized HAVE and trailing frame data,
not a public-swarm workload. Verify large torrents and cross-platform
behavior separately. Compiler/GC optimization is not changed in this phase.

## Parallel snapshot regression

The mapKeys runtime helper manages its own reader guard. Both emitters must
exclude tj_map_keys from the generic runtime writer-lock wrapper; otherwise
parallel snapshots deadlock on a nested reader acquisition. The focused
fixture exercises two simultaneous readers, including GC-stress runs.

## Preview qualification

Linux Stage 0: 171/171 source checks, Go tests, 172 builtin signatures,
7 clean rejections and 24 focused profile/GC executions passed. During
iteration, Stage 0 and Stage 1 also passed 38 generic negative cases and
16 generic profile/GC executions per compiler, and the tracker, HTTPS,
dual-stack and CLI-transfer networking groups. Full deterministic Stage 2
bootstrap, full sanitizer and network matrices, and macOS validation are
not release-qualified by these focused tests.


<a id="compiler-history-phase-ad-safety-preview"></a>

## Historical note: PHASE_AD_SAFETY_PREVIEW

# Phases A–D safety follow-up

This revision advances, but does not complete, the A–D language modernization
roadmap. Compiler optimization remains paused. No new Go runtime dependency
has been introduced into native applications.

## Implemented

- A: `DownloadEngine` sparse peer bookkeeping now uses invariant int, string
  and bool maps rather than `map[string]any`. The multi-file web seed state is
  a typed `MultiWebState`, with call sites migrated. Sparse string keys and
  existing default values remain; no scheduler policy change is intended.
- B: integer division and remainder by zero throw a catchable `division by
  zero` error in scalar and boxed native execution. The ABI registry marks
  both helpers fallible so both compilers generate propagation edges. Signed
  minimum divided by -1 continues to wrap; native floating point division
  retains IEEE-754 semantics. No general arithmetic overflow rule changed.
- C: `resultMapErr`, `resultAndThen` and `optionAndThen` provide typed result
  and option composition. The generic negative harness requires exit status 1,
  a nonempty diagnostic and no panic/crash markers, checks the specialization
  budget and duplicate assignment diagnostics, and covers 30 negative cases.
- D: two-target assignment destructuring for existing mutable identifiers,
  e.g. `a,b = pair()`, evaluates its tuple expression once and rejects
  duplicate, immutable, ill-typed or non-tuple targets. This is implemented
  in the Go and TJ frontends using a GC-visible temporary. Arbitrary arity
  and field/index targets remain unsupported.

## Remaining

Typed protocol replies, remaining DHT/peer dynamic state and binary path
migration (A); full aggregate erasure, native exception and effect inference
qualification (B); generic inference, constraints, methods, module-qualified
names, hygienic/unused template validation and `?` propagation (C); arbitrary
arity tuples/callables, anonymous functions, implicit lexical captures and
closure lifetime optimization (D). The web and math phases
are unchanged by this revision.


<a id="compiler-history-phase-af-closeout"></a>

## Historical note: PHASE_AF_CLOSEOUT

# A–F closeout candidate: implementation and qualification ledger

Baseline: `tj-src-af-language-safety-closure-preview.zip`, previously validated on macOS. This archive is a development candidate, **not** a declaration that A–F are fully complete.

## Implemented

- A: carry saturating endpoint integrity penalties from closed sessions into bounded retries. Clean successful endpoints precede unproven endpoints, then previously successful but penalized endpoints. Multi-source hash errors are not sufficient evidence for permanent bans.
- B: eight serial/parallel Boolean C runtime entry points now return `_Bool` instead of `int`, agreeing with the generated LLVM `i1`. Parallel typed Boolean getters validate the stored tag under the read guard. `tests/native_abi_audit.py` compares runtime declaration return widths and argument arities against host Clang-generated C IR, including parallel declarations. This is a signature audit, not a complete calling-convention, pointer-layout, ownership, or effect proof.
- C: infer from lexical block bindings, parenthesized expressions, explicit typed constructors and a single index expression on a typed name. The normal checker still validates the expression. General inference, generic methods and unused-template body type checking remain open.
- D: direct calls resolved by the type checker rather than a token scan; handles statically typed callable expressions, including fields, arrays, returned callables, generic specializations and captured callable values. Nested statement-bodied closures retain lexical environment types. Existing ordinary snapshot captures and explicit managed CaptureCell semantics remain. Automatic boxing of ordinary mutable captures is not implemented because it would change the established snapshot contract; a deliberate language design decision is needed before changing that contract. Some lambda-body restrictions remain.
- E: reject explicit private type references in exported namespaced signatures and public members; reject source dynamic cast literals that name compiler-reserved types. Opaque/erased and inferred private type escape analysis remains incomplete. Synchronization contract is retained, not formally proven.
- F: `tests/native_af_closeout.py`, `tests/native_abi_audit.py`, new examples, and a unified qualification runner. Independent native runtime, GC, scheduler, and GUI retained. No new Go/Python runtime dependency.

## Local evidence (Linux)

- Go tests passed.
- Stage 0 checked 196/196 source entries; Stage 1 was rebuilt from modified sources.
- Stage 0 closeout: 8 clean rejections, 30 profile/GC executions (-O0, -O3, -Os, full and generational stress).
- Stage 1 closeout: 8 clean rejections, 10 focused -O3 full/generational stress executions. Earlier longer runs reached the retry fixture but hit the tool execution limit; the focused run with auto compiler workers and generational compiler GC completed.
- ABI audit: 244 distinct declaration widths/arities per compiler; context-switch assembly compiled for Linux x86-64/AArch64 and Darwin x86-64/arm64 (not runtime execution on all four).
- Stage 0 prior C–E suite: 21 clean rejections, 30 profile/GC executions. Prior A–F remaining suite: 9 clean rejections, 42 profile/GC executions.
- Both compiled torrent clients passed controlled two-peer verified downloads and the four-stalled-handshake recovery fixture.

## Remaining acceptance gates

Full deterministic Stage 2 bootstrap, full Stage 1/2 source-tree and closeout matrices, full network regression, targeted ASan/UBSan and TSan, macOS runtime qualification, Linux/macOS scalability, public-swarm validation, comprehensive aggregate/ABI and exception audit, generic methods and general inference, unused-template checking, automatic shared mutable capture design/implementation, opaque private-type checking, and formal synchronization verification remain required. Do not treat passing the targeted tests as closing those gates. Phase 6 remains paused.


<a id="compiler-history-phase-af-constraints-adaptive-preview"></a>

## Historical note: PHASE_AF_CONSTRAINTS_ADAPTIVE_PREVIEW

# A–F constraints and adaptive discovery preview

This is an incremental development revision, not a declaration of A–F completion.

- A: an adaptive handshake pool targets up to eight pending connections with no active peers, four with one to three active peers, and two with four or more active peers. Active plus pending connections respect maxPeers; existing attempts are retained as the target shrinks. IPv4 and IPv6 candidates alternate when both exist. DHT can begin earlier when known peers cannot connect (private torrents still prohibit DHT). New controlled regression puts four stalled peers before a healthy peer.
- B: duplicate struct literal fields rejected, bracketed endpoint validation tightened, and download configuration limits enforced: timeout 1–300000 ms, refresh ticks 1–10000000, DHT queries 1–128, max peers 1–1024, max ticks 1–1728000, seed seconds 0–86400. These are preview resource policy choices, not protocol limits.
- C: conservative structural generic inference from typed map/array/nominal generic arguments; single nominal interface constraint per type parameter. Concrete instances must satisfy the constraint. Constraints are validated even on unused declarations, but arbitrary unused template bodies are not fully type checked.
- D: direct calls and expression lambdas in lexical blocks of non-generic free functions, with scope-aware binding/shadowing. Captures remain shallow snapshots; mutable reference objects remain shared. No shared mutable scalar capture cells or general statement-bodied/nested lambda expressions.
- E: quoted imports with `as` aliases for explicitly named namespace modules. Aliases are file-local; module privacy and full visibility are not implemented.
- F: new `tests/native_af_completion.py` and `tests/bittorrent_connection_pool_integration.py`, integrated pool case in the network regression runner.

## Qualification

After rebuilding on the target host:

```sh
python3 tests/native_af_completion.py ./tjc ./tjc-stage2-rebuilt
python3 tests/native_af_followup.py ./tjc ./tjc-stage2-rebuilt
python3 tests/native_cde_language.py ./tjc ./tjc-stage2-rebuilt
python3 tests/native_generic_functions.py ./tjc ./tjc-stage2-rebuilt
python3 tests/check_source_tree.py ./tjc ./tjc-stage2-rebuilt
sh scripts/test/test-network-regression.sh all
TJ_SANITIZER_FIXTURES="af_generic_constraints_test af_structural_inference_test af_scoped_callables_test af_network_policy_test namespaces/aliases" sh scripts/test/test-native-sanitizers.sh all
```

Remaining: public swarm reliability, precise effects and aggregate/native ABI auditing, generic methods/general inference/unused-template body checking, unrestricted callable invocation and statement-bodied/nested/mutable closures, module visibility, Unicode iteration efficiency and a stronger memory model. Complete deterministic bootstrap, sanitizer and cross-platform qualification for this revision remain required. Independent native runtime and GC, native compiler, and lightweight scheduling remain in place. Phase 6 optimization is still paused.


<a id="compiler-history-phase-af-followup-preview"></a>

## Historical note: PHASE_AF_FOLLOWUP_PREVIEW

# A–F follow-up preview

This revision advances but does not finish A–F. The validated C–E preview is the baseline. The GUI example, independent native GC and task scheduler are preserved. No Go/Python runtime dependency is added.

## A/B
- DhtState/DhtJob/DhtReply, PexReply, PeerHandshake, MagnetInfo and WebSeedReport replace the remaining dynamic string-keyed maps in lib/. Callers in the source tree use fields. No map[string]any spelling remains in lib/; typed maps still serve legitimate keyed lookup.
- Validate compact node-record widths, expected transaction length and response size; reject invalid magnet hex hashes and invalid compact merge widths. Reject zero/negative piece length in web fallback.
- Refill both existing bounded peer handshake slots, subject to maxPeers. Do not declare endpoint exhaustion while another handshake is pending. This is not a public-swarm performance qualification or a full scheduler redesign.

## C/D/E
- Infer flat numeric literal arithmetic and local bindings initialized with it; more complex expressions still require explicit types.
- Mixed-success-type Result/Option propagation for same-module direct non-generic calls with matching explicit result family and error type spelling. Unknown operand types use the previous exact-type rule. No general nested expression lowering.
- Direct callable invocation for known callable parameters and local bindings in immediate non-generic free-function bodies. .call remains available for other existing cases. No new closure capture semantics.
- Direct map iteration snapshots keys once; arrays, strings and binary sequences keep their existing live semantics. New polymorphic iterationSequence runtime helper shares mapKeys locking behavior and typed checker/LLVM rules. This adds a helper call at the start of sequence iteration; profile bootstrap overhead before resuming optimization work.

## F
New tests/native_af_followup.py checks exact stdout and clean rejections across -O0/-O3/-Os and both full and generational GC stress. Existing negative fixtures updated for features that are now valid. New protocol fixture covers malformed DHT, invalid compact width and private PEX. Run on the target:

```
sh selfhost/bootstrap.sh -O3
python3 tests/native_af_followup.py ./tjc ./tjc-stage2-rebuilt
python3 tests/native_cde_language.py ./tjc ./tjc-stage2-rebuilt
python3 tests/native_generic_functions.py ./tjc ./tjc-stage2-rebuilt
python3 tests/native_ad_e_followup.py ./tjc ./tjc-stage2-rebuilt
python3 tests/native_language_core.py ./tjc ./tjc-stage2-rebuilt
python3 tests/check_source_tree.py ./tjc ./tjc-stage2-rebuilt
sh scripts/test/test-network-regression.sh all
TJ_SANITIZER_FIXTURES="af_language_followup_test af_protocol_validation_test map_keys_test lambda_capture_test" sh scripts/test/test-native-sanitizers.sh all
go test ./...
```

## Still open
Public-swarm reliability and comprehensive network testing; aggregate erasure, ABI and precise exception-effect audit; general type inference, generic methods and constraints, unused template checking; nested and statement-bodied closures, shared mutable scalar cells; general callable invocation; import alias/visibility, formal concurrency model, efficient Unicode iteration; deterministic Stage 2 and full sanitizer/cross-platform qualification for this revision. Phase 6 optimization remains paused.


<a id="compiler-history-phase-af-remaining-preview"></a>

## Historical note: PHASE_AF_REMAINING_PREVIEW

# A–F language, safety and retry follow-up

Based on the constraints/adaptive preview. The native runtime, independent GC, scheduler and GUI remain in place.

- A: fresh discovered endpoints precede retries; bounded one-round retries prefer prior successful endpoints, wait 250 ms, and preserve fresh endpoint cursors. This is not a comprehensive reputation/ban algorithm or public-swarm qualification.
- B: native exception edges use a conservative direct-call fixed point. Unknown/indirect calls remain fallible; explicitly emitted local handlers remain. The existing builtin and ABI effect declarations are trusted inputs. This is not a full aggregate/ABI audit.
- C: `T: Named & Scored` requires both interfaces, with separate witnesses; duplicate and unknown constraint names are rejected. Generic methods, general inference and unused-body checking are not completed.
- D: nested expression lambdas (16-level limit), and statement lambdas as a complete binding initializer or return expression. Explicit `CaptureCell[T]` from `lib/functional` shares state through `value`; ordinary captures retain snapshot semantics. Block lambdas reject rebinding captures, shadowing captured names, local named functions, match, nested lambda declarations and unsupported interpolation/propagation. Use `.call()` inside lambda bodies. Automatic mutable scalar boxing and unrestricted callables remain open.
- E: `private`/`public` top-level declarations in named modules, file-local aliases and direct-import visibility; default public preserves existing exports. Qualified private symbols are inaccessible to other modules. Inferred private types can still escape a public API; full opaque type checking is not implemented. Unicode for-each uses an O(n) scalar snapshot, including U+0000 and replacement characters for invalid UTF-8. See the language specification and runtime memory model below.
- F: focused native tests in `tests/native_af_remaining.py` and direct-call effect unit tests. Run both compiler versions with `python3 tests/native_af_remaining.py ./tjc ./tjc-stage2-rebuilt`. Full deterministic bootstrap, networking, sanitizers and scalability must be qualified for the exact revision.

See `docs/RUNTIME.md` for the synchronization contract. Phase 6 performance work remains paused. This is a development preview, not completion of every A–F requirement.


<a id="compiler-history-phase-b-closeout-preview"></a>

## Historical note: PHASE_B_CLOSEOUT_PREVIEW

# Phase B closeout development preview

This is an incremental implementation, not a release certificate. The extended Phase B baseline previously passed 265 entries across five optimization levels on both compilers and Linux/macOS. Those results do not certify this modified tree.

## Changes

- B.2/B.10/B.15: opt-in native retained target tape (`TJ_COMPILER_NATIVE_COMPACT_TARGET=1`). Packed integer IDs reference an interned operand pool; verification checks ID ranges, and rendering decodes each record. The interning index is released on registration and operand storage is released after serialization. The existing Go packed tape remains in place. This is final emission storage, not full mutable numeric SSA/type arena unification. The native reference path remains the default because compiler-sized packed qualification timed out.
- B.4: both compilers compare the existing root-slot coloring to a stable degree-first alternative on the same interference graph. Use the alternative only if it saves slots; existing physical verification remains required.
- B.5: bounded independent parameter-origin traversal for conflicting private traced root slots, with conservative fallback. This improves borrow summaries, not general alias/escape completeness.
- B.8: internal mutable module slots, rooted in both native collectors and VM memory, with synchronized individual loads/stores, checked initialization and publication of managed payloads. Internal builtins are gated by `TJ_COMPILER_INTERNALS=1`. Compound updates require explicit synchronization. Ordinary global declarations, cross-module symbols, static typing, initialization order and lowering to these slots remain unfinished. Slot IDs are limited to 0..1048575.
- B.11: `TJ_COMPILER_BACKEND=strict` selects the strict retained backend in both command-line drivers, setting the strict gates and overriding older conflicting backend flags. Unset preserves existing diagnostics and compatibility behavior. This is an explicit migration selector, not legacy backend removal. Go Stage 0 and VM are retained.
- B.13/B.14: the expanded Phase B script adds strict module-slot and packed native tape checks. The manual macOS interactive AppKit harness tests actual event fixtures with both schedulers on each compiler; Linux refuses to certify them.

## Qualification

`bash scripts/test/test-phase-b.sh` runs the standard O3 bootstrap and automated matrices. For AppKit, in a logged-in Mac graphical session run:

```
python3 tests/native_appkit_interactive.py verification/phase-b/tjc-stage0 verification/phase-b/tjc-stage2-rebuilt --report-json verification/phase-b/appkit-interactive.json
```

Follow the interaction prompts. The release certificate intentionally remains blocked until actual remaining architecture and full release checks are completed. Linux development: final Go unit tests passed; strict Stage 1 and Stage 2 builds completed (O3 emission/O0 link); rebuilt IR attempt reached finalization but timed out before writing. Final module-slot suite passed 8 native runs and one VM run, plus both internal API gate checks. Final retained verifier passed 52 graph checks (4 executions, each 2 valid and 11 invalid). The final Stage 2 native packed/reference comparison passed 25 application/profile pairs. The final Stage 0/Stage 2 CFG suite passed 56 native executions at O3. Full current five-profile qualification, packed compiler-sized comparison, standard O3-linked reproducible self-host, full sanitizer/network regression and interactive AppKit are not yet qualified on this tree.


<a id="compiler-history-phase-b-extended-preview"></a>

## Historical note: PHASE_B_EXTENDED_PREVIEW

# Phase B extended strict qualification preview

Baseline: strict dispatch preview. The Go Stage 0 compiler remains in-tree and the independent C runtime and collector are unchanged. This is an incremental development revision, **not** a certificate that B.2–B.16 are complete.

## Implemented

- Strict retained lowering no longer depends on optional optimization passes being active. O0 and O1 select the typed path under the strict gates in both compilers; O0 still disables optional optimization. Ordinary compatibility behavior is unchanged outside strict retained mode.
- Stage 0 final target tape uses numeric instruction kinds, 32-bit offsets and tagged 32-bit immediate/interned-string operands. Final ABI validation precedes packing; original bodies and candidate references are released as they are consumed. The reference retained renderer can be selected using `TJ_COMPILER_COMPACT_TARGET=0`; this is an arena ablation, not compatibility fallback. It does not yet unify mutable semantic IR, type pools, or the native TJ tape's string storage.
- Native target verification derives dense numeric block identities and actual CFG predecessor sets and rejects duplicate, missing and nonpredecessor phi inputs. No textual LLVM parsing is involved. The targeted positive/negative driver extracts the actual checked-in verifier.
- All five profile choices are supported by the strict source audit, focused CFG/dispatch drivers, and additional self-checks. Existing external network and sanitizer drivers use a strict adapter that explicitly emits retained IR, checks the trace, links only the freshly emitted file, and atomically publishes successful outputs. The adapter rejects compatibility trace or missing retained evidence and never retries compilation.

## Local Linux evidence

- Go packed target compiler and native rebuilt compiler: 265/265 source emissions each at O0, O1, O2, O3 and Os (2,650 combined). Native bootstrap compiler was emitted at O3 and linked at O0 because the standard O3-link bootstrap exceeded this environment's time limit. The successive native generations emitted identical IR and produced byte-identical O0-linked binaries. The Go packed tape emitted identical Stage 1 compiler IR to the reference tape. Standard O3-linked reproducibility and new macOS qualification are outstanding.
- Go unit suite passed. Packed/reference retained renderer comparison: 26 byte-identical IR comparisons, including selfhost and five programs across five profiles.
- Five exact-output dispatch fixtures across five profiles, both compilers, full/generational GC and normal/stressed collections: 200/200 executions on the final builds. Native verifier: four executions, each accepting one valid and rejecting five invalid graphs.
- Earlier builds within this revision (before final Go tape packing): BitTorrent protocol, buffered frames, fragmented TCP peer connection and selected ASan/UBSan runs (two fixtures, three scheduler/worker configurations per compiler, generational GC) passed. The full sanitizer/network matrix has not been run. No runtime code changes were made.
- A managed-phi alias extension was investigated, but reverted because the semantic verifier currently allows only scalar phis; no verifier weakening was retained.

## Test

```sh
bash scripts/test/test-phase-b.sh
```

This runs the standard O3-linked bootstrap and existing strict development suite, then extends the emission and execution profile matrix, exercises the retained verifier and Go tape ablation, runs existing networking regression and ASan/UBSan/TSan harnesses through the strict adapter under both collectors, and runs GC policy qualification. Results are in `verification/phase-b/`. The aggregate script has been syntax-checked and individual listed suites tested, but the complete aggregate command has not been executed in the development container. The existing `bash scripts/test/test-strict-cfg.sh` remains a narrower gate. `selfhost/strict-bootstrap.sh` continues to block the full release certificate.

## Open work

B.2/B.10: unify mutable SSA, structural type and operand arenas in both compilers; native target operand interning and measured peak memory/performance remain open. B.4/B.5: broader interprocedural GC root, alias and escape proofs. B.6/B.7: additional generated exception-edge and concurrency verification, full sanitizer matrix. B.8: general mutable module-global storage with explicitly specified initialization and rooting (existing module-local entry statements retain main-then-module semantics). B.9/B.15/B.16: finish all native and Go finalization/serialization architecture, including generated edges and declaration representation. B.11: retire the legacy native backend only after replacement qualification; do not remove Go or the VM. B.12/B.13: all execution cases and scalar regression/performance qualification. B.14: remaining interactive AppKit validation. No new macOS claim is made for this revision.


<a id="compiler-history-phase-b-final-closeout"></a>

## Historical note: PHASE_B_FINAL_CLOSEOUT

# Phase B structural closeout candidate

Baseline: Mutable Arena preview. Go Stage 0 (including its independent diagnostic
reference path), native TJ, VM, independent C runtime and collector are retained.
The native compatibility emitter remains removed.

## Structural completion scope

- B.2: graph-owned numeric SSA operand and phi predecessor spans now cover
  rewritten instructions from call inlining, specialization, CFG pruning and
  scalar replacement. Function, direct-call, constructor and method signatures
  use interned numeric type IDs and packed/capped parameter spans in both
  retained compilers. Names are decoded at checking/ABI boundaries. Go also
  copies remapped branch targets into its predecessor slab. Native branch
  destinations remain bounded numeric CFG lists (zero, one or two entries);
  they are not retained instruction operand vectors. Scratch worklists, analysis
  arrays, decoded type spellings and front-end declarations are intentionally
  outside the retained instruction arena. Empty synthetic vectors have no
  payload. Optimizing these allocations is Phase 6 work.
- B.15/B.16: Go production lowering constructs the same 17 canonical target
  record kinds used by native TJ directly. The old 44 construction-shape
  conversion exists only in a differential unit-test oracle. Typed call/phi
  pairs are intentionally retained for analysis and packed into canonical field
  order at the tape boundary. Each compiler keeps its independent implementation.
- B.4: physical root layouts are checked against root-store and root-clear
  interference. The new Go test enumerates reachable live-root states for 500
  seeded small graphs (including cycles), independently of the per-root proof.
  Native model fixtures exercise valid loop safepoints, reuse and rejection.
  Unverified sharing still falls back to dedicated slots.
- B.5: tests verify derived child aliases from array/map/field reads, safe read
  operations, return/task/heap publication, and unresolved callee dependencies.
  No proof is assumed for an unknown callee; only the closed verified
  pointer-free scalar-box subset is eligible for stack promotion. General
  optimization of escaping or arbitrary managed object lifetimes is Phase 6,
  not a promise of complete alias inference for arbitrary code.
- B.7: native worker planning reads the published registry; clone proposals
  have independent graph arenas; specialization registration commits after
  joining worker proposals in source order. The deterministic test compares
  exact retained IR under requested worker counts 1/2/4/auto, across five
  profiles and O3 self-hosting. It requires evidence of actual parallel native
  workers. Go's strict retained lowering is serial, and its test checks
  requested-worker invariance, not parallel Go execution.

## Qualification boundaries

Run the complete exact-revision suite on Linux and macOS, including the new
`native_phase_b_audit.py` and `native_phase_b_parallel.py`. The release
certificate is separate from implementation closeout. Do not transfer a pass
from the intermediate signature revision or the prior Mutable Arena revision
onto this source tree. Preserve failed/incomplete attempts as diagnostics.

Phase 6 should measure and reduce compiler allocation, runtime/GC overhead,
parallel scheduling and packed tape latency on identical source workloads.
Keep the Go reference compiler and compare normal and low-power Mac modes
separately. Do not broaden the scope of Phase B to require unlimited speedups.


<a id="compiler-history-phase-b-global-arena-preview"></a>

## Historical note: PHASE_B_GLOBAL_ARENA_PREVIEW

# Phase B global and arena preview

The strict retained backend is now the default for both CLI compilers at every optimization level. An explicit `TJ_COMPILER_BACKEND=reference` remains available for diagnosis; legacy code is not yet physically removed. The Go frontend, VM and independent runtime and collectors remain in tree.

## Source globals

An explicitly typed initialized `var` at module level is a mutable global. The checked module graph orders dependencies before importers, and each global initializes in declaration order before the user entry function. For example:

```tj
var count: int = 0
var values: []int = [1, 2]
fn increment() -> int:
    count += 1
    return count
fn main():
    println(increment())
```

Namespaces support `public var` and `private var` with explicit type and initializer. Imported public globals can be used via namespace and import aliases. Private declarations remain inaccessible outside their declaring module. Global and local shadowing uses checked symbol IDs; compiler-owned nominal cells keep static payload types. Native globals use the existing synchronized, rooted module slots; VM uses its independent slot implementation. Compound operations are not atomic: callers must synchronize concurrent read-modify-write or mutation of shared payloads. A read before initialization is an error. Untyped or initializer-free root declarations retain historical executable scope, not persistent global storage. General inferred/zero-initialized and immutable globals are not introduced by this revision. The reference native backend deliberately rejects source globals.

## Numeric IR and borrow analysis

Go verifies dense SSA IDs using a bounded definition table and per-function structural numeric type identities, rejecting incorrect definition counts before allocating the table. Native verification and optional columnar emission share the same per-function type arena abstraction, including numeric child IDs for array, map, box, slot and private stack array types. Original spellings are retained for ABI rendering. This is a step toward a unified numeric representation, not removal of strings from all mutable instructions, signatures, and passes. Both implementations independently account for repeated call argument dependencies, so noncapture proofs no longer reject a parameter only because it appears more than once. A capture at either callee position still invalidates the caller proof. Unknown operations and heap aliases remain conservative.

## Qualification and benchmarking

`tests/native_source_globals.py` runs the new source fixture across all five optimization profiles and two collectors, with and without stress, with internal operations disabled. It also checks visibility, type errors, duplicate declarations, direct internal API use, reserved identifier rejection and VM output. It creates temporary fixtures so the original 265-entry corpus is unchanged.

`tests/native_packed_representation_bench.py C0 C2 --trials 3 --report-json report.json` measures fresh-process strict emission only, alternating packed/reference order. Peak RSS is normalized to bytes on Linux and macOS. It refuses to compare nonidentical output hashes, missing strict-path evidence, failed runs or missing RSS. Avoid concurrent workload during benchmarking and record power mode separately. The packed native tape remains opt-in until measured.

The additional `tests/native_global_alias_edges.py` checks concurrent source-global publication, premature initialization rejection, and repeated-argument noncapture summaries. Its report explicitly distinguishes summary evidence from stack promotion: the strict retained backend does not yet consume these facts for general stack boxing. `tests/native_target_tape_ablation.py --columnar` checks the native columnar path separately from final-emission packing. Older diagnostics that toggle backend gates use the explicit reference selector; those historical ablation suites are separate from strict qualification.

The standard qualification scripts preserve the architecture-release gate. A passing source matrix does not prove general alias/escape analysis, complete arena migration, full execution qualification, physical legacy retirement or AppKit interactive behavior. See the accompanying qualification reports for actual revision-specific results.


<a id="compiler-history-phase-b-global-stack-preview"></a>

## Historical note: PHASE_B_GLOBAL_STACK_PREVIEW

# Phase B global and stack promotion preview

This revision supersedes the global-declaration and borrow-analysis limitations described in PHASE_B_GLOBAL_ARENA_PREVIEW.md. It is a development preview, not an architecture release certificate. Keep Go Stage 0, the self-host compiler, the VM, and the independent runtime and collector.

## B.8: global declarations

Mutable private/root globals may infer their types from initializers. Explicitly typed primitive and collection globals may omit their initializer and receive the documented default. Exported globals require an explicit type; private types remain prohibited in public signatures, but public initializers can access private declarations in their own namespace. Nominal and dynamic globals require an explicit initializer. Globals are initialized before the entry point and access before initialization is rejected. Synchronize compound updates. See the language specification and `tests/native_source_globals.py`.

## B.5: retained stack boxes

Both retained backends now consume resolved interprocedural borrow facts to promote a bounded subset of pointer-free scalar boxes. Candidates are entry-block definitions in functions with at most 512 SSA values, with at most 16 candidates and no edge back to the entry block. Transparent widen aliases are followed to a fixed point; only root operations, unbox, widening, and synchronous direct call operands are permitted. Every call argument dependency must resolve noncapturing. Return, store, unknown consumer, task publication, and unsupported graphs remain heap-allocated. The rewrite retains typed target records and uses the existing 64-byte aligned stack-box ABI (16-byte alignment), preserving root bookkeeping. No new native runtime dependency is introduced. The pass is gated by the existing escape/stack-box options; `TJ_COMPILER_RETAINED_STACK_BOXES=0` is the ablation switch. This is not general alias analysis or arbitrary managed object stack allocation.

`tests/native_global_alias_edges.py` now requires actual promotion of the safe caller, heap retention of the capturing caller, and correct behavior under both collectors and schedulers. `tests/native_retained_stack_sanitizers.py` instruments emitted IR and the independent C runtime with ASan/UBSan; it exercises the same fixture with stress collection and stack-use-after-return checking. Leak checking is disabled for this focused safety test, not qualified by it.

## Open architecture gates

Numeric mutable SSA/type arena unification, general alias analysis, physical legacy-backend removal, and complete serializer unification remain open. Packed representation is unchanged by this revision and remains subject to its measured memory/time tradeoff. Full revised cross-platform qualification and the remaining Linux runtime matrix are required. The previous revision's results are a baseline, not qualification of this source tree. Do not remove the Go compiler or VM. No changes to the native runtime or collector are included.


<a id="compiler-history-phase-b-mutable-arena"></a>

## Historical note: PHASE_B_MUTABLE_ARENA

# Phase B mutable numeric arena preview

This revision uses the Retained-Only preview as its baseline. Go Stage 0,
its diagnostic reference backend, the TJ compiler and VM are retained;
the native compatibility backend remains removed. The independent C
runtime and collector are unchanged.

## Mutable storage

Native SIR instructions store primitive type codes or negative indices into
an interned graph-local type table, and operand/incoming vectors are spans
into append-only packed words. Synthetic instructions can own separate
spans. Copies preserve earlier immutable spans; bounds checks reject invalid
span metadata before verification. Go ValueID is int32, instruction type
references use the structural type arena, and construction operands and phi
predecessors are copied into capped slices in shared word slabs. Optimizer
rewrites can still construct separate vectors, and signature/terminator
metadata is not fully converted to numeric IDs. This is not a claim that
all mutable metadata resides in one allocation.

## Target serialization

The Go renderer converts its 44 specialized construction shapes to the 17
canonical target kinds used in native TJ. The old Go format strings survive
only in a differential unit-test oracle. Packed and unpacked emission share
the final renderer. Native and Go remain independently implemented, not a
single shared binary library. Legacy native module-header/body fields and
unused final-edit materialization structures have been removed.

## Analysis and verification

Borrow provenance follows managed child reads (array/map/field) while
conservatively retaining escape effects if a derived child escapes. Unknown
calls and mutations are not made noncapturing by assumption. Physical root
verification checks empty/incomplete layouts, unused physical slots and
invalid root operands. The mutable-arena suite executes the existing packed
IR and root-interference models under both collectors and stress modes.

## Qualification

The intermediate type-arena build and final shared-slab build have separate
Linux reports. Never treat the intermediate network/sanitizer passes as
qualification of the final revision. The final O3 Linux bootstrap passes;
macOS must be retested with the new source. The release certificate remains
blocked until the exact release tree passes required qualifications and the
remaining architectural invariants are audited.


<a id="compiler-history-phase-b-retirement-preview"></a>

## Historical note: PHASE_B_RETIREMENT_PREVIEW

# Phase B retained-only native compiler preview

The native driver accepts the default or explicit strict backend only. The old
native compatibility function/module emitter and text import/finalization paths
have been removed. Go Stage 0 and the VM remain in tree; Go's historical
reference selector is retained. The retained packed/unpacked render modes are
not legacy backends. The `sirLowerBody` inspection function now decodes verified
retained records, not a legacy function emitter.

Go IR opcodes are numeric and match native IDs 1–55. Native packed and unpacked
operands use the shared span renderer. Private root-slot aliases participate in
bounded scalar stack promotion; duplicate physical root-site IDs fail closed.
These are incremental changes, not a fully unified mutable SSA/type arena or
complete general alias analysis.

The historical compatibility-ablation Python tests remain in tree, but are no
longer part of the native two-compiler default test runner. They depend on the
removed native reference backend, so their original native assertions are not
applicable to this revision. Some require further migration; they are not
counted as passing tests. The retained-only replacement qualification checks
backend rejection, renderer equivalence, safe/unsafe private-slot aliases,
and GC/scheduler execution. The division runner retains its Go-only boxed
ablation. See `tests/native_retirement_qualification.py` and the strict corpus.

The architecture release certificate remains blocked until the outstanding
mutable arena, broader alias analysis, final serializer consolidation, and full
platform qualification are complete.


<a id="compiler-history-phase-cde-language-preview"></a>

## Historical note: PHASE_CDE_LANGUAGE_PREVIEW

# C–E language preview

Based on the A–E typed protocol and tuples revision. The native runtime,
standalone applications and Torrent CLI/GUI are preserved. The independent GC
and task scheduler have not been changed; no Go or Python runtime dependency
has been introduced. Phase 6 optimization work remains paused.

## Implemented in both compiler frontends

- C: conservative free-function generic inference from scalar literals,
  direct typed/literal local bindings and parameters, and array-prefix
  formal types. Canonical type evidence must agree; other cases require
  explicit type arguments. Existing specialization budget remains 256.
- C: statement-terminal `?` on a simple let/var RHS in functions returning
  the same explicit `Result[T,E]` or `Option[T]` as the operand. Success
  unwraps once, failure returns the original payload/absence, using ordinary
  match/return/finally lowering. No implicit error conversion or mixed success
  type is permitted. The transform checks same-scope duplicate declarations.
- D: zero through eight argument managed callable signatures, including void
  returns, named function references and leading-argument binding. Invocation
  uses `.call`; the ordinary checked interface and GC tracing paths are reused.
- D: expression-bodied `lambda[Args...,R](names: expression)` with automatic
  shallow lexical snapshots of typed parameters and direct local bindings.
  Scalar captures are by value; captured mutable aggregates remain shared.
  Return a lambda from its enclosing function or store it in a typed callable.
- E: opt-in `namespace Name` and explicit `Name::symbol` references; qualified
  named types and generic declarations can coexist across imported modules.
  Namespaces remain shared across the loaded graph. Existing flat quoted
  imports are unchanged. `as` imports and export visibility are not included.

See `docs/LANGUAGE_SPEC.md` for precise syntax and limitations. These are
first qualified subsets, not completed C–E phases. The implementation uses
source-token lowering rather than a new generalized typed AST or function ABI.
There is no change to the frozen VM parity policy.

## Qualification

```
sh selfhost/bootstrap.sh -O3
python3 tests/native_cde_language.py ./tjc ./tjc-stage2-rebuilt
python3 tests/native_generic_functions.py ./tjc ./tjc-stage2-rebuilt
python3 tests/native_ad_e_followup.py ./tjc ./tjc-stage2-rebuilt
python3 tests/check_source_tree.py ./tjc ./tjc-stage2-rebuilt
go test ./...
```

The new suite checks exact stdout and clean negative diagnostics across -O0,
-O3 and -Os with both full and generational GC stress. It covers zero/eight
argument callables, void callbacks, bound zero-argument callables, escaping
closures, mutable aggregate reference snapshots, conflicting inference,
array element inference, namespace nominal separation, success/failure
propagation, single evaluation and finally cleanup. The suite is not a
complete closure/exception/namespace safety proof.

## Remaining

- C: complete typed generic inference, structural type unification, generic
  methods, trait constraints, checking unused templates, result propagation
  across differing success types, typed/nested expression positions.
- D: general first-class tuple types and literals; statement-bodied and nested
  closures, arbitrary callable arity, direct invocation, mutable captured
  cells and scope/escape analysis, concurrency qualification.
- E: full module import aliasing/visibility, direct map iteration, efficient
  Unicode iteration and formal memory model.
- A/B/F: public-swarm reliability, remaining DHT/PEX migration, aggregate
  erasure and exception boundary/effect audits, full cross-platform and
  sanitizer qualification.


<a id="compiler-history-phase-g-native-math-preview"></a>

## Historical note: PHASE_G_NATIVE_MATH_PREVIEW

# Phase G native mathematics preview

Baseline: the A–F closeout candidate. Deferred A–F requirements are tracked in the historical A–F changelog entries; Phase 6 optimization remains paused. Phase G adds a namespaced native binary64 and checked signed-64-bit integer math library. See `docs/LIBRARIES.md` for the API and documented limits.

The original math-only revision contained 181 registry entries, including eight math bridge entry points. The G/I follow-up adds three loopback TCP server primitives (184 total). The Go and TJ generated tables must match the canonical registry, and the embedded runtime must match the C runtime. Linux native builds link libm; Darwin uses libSystem. The frozen VM rejects the native math bridge explicitly. No additional application runtime or bundled dependency is required for mathematics.

## G/I follow-up

Factorial, integer square root and checked integer absolute value are now implemented in TJ. Mean uses a power-of-two scaled fallback for finite inputs whose intermediate sum overflows. Sumprod includes FMA residuals for finite products. See the math guide for remaining precision limitations.

## Qualification

Run `sh scripts/test/test-math-library.sh ./tjc ./tjc-stage2-rebuilt` after bootstrap. The suite verifies the builtin registry, native ABI declarations, mathematical smoke tests at three optimization levels under full and generational GC stress, Python math oracle checks, and parallel execution under both schedulers. Run `sh scripts/test/test-af-closeout.sh` and `sh scripts/test/test-network-regression.sh all` for the existing language and networking suites. A focused sanitizer run can use `TJ_SANITIZER_FIXTURES="math_test math_parallel_test af_callable_resolution_test" sh scripts/test/test-native-sanitizers.sh all`.

Remaining Phase G work: broader special-value/ULP and platform precision qualification, optional arbitrary precision and later scalar lowering/constant folding. Source archive changes require fresh bootstrap and qualification; previous package test logs do not certify a modified binary.

Follow-up: finite mean and sumprod now use exact fixed-limb accumulators in TJ; `native_math_edges.py` tests rational-oracle results. No arbitrary precision user integer type or Phase 6 scalar lowering is introduced.


<a id="compiler-history-retained-module-optimization"></a>

## Historical note: RETAINED_MODULE_OPTIMIZATION

# Retained module optimization preview

The native direct module path now retains structured function signatures and
runtime declaration records in addition to the existing packed body tape.
It emits those records during final serialization, with no preformatted
preamble or function headers. Modules with legacy globals or unsupported
bodies are still hybrid and are explicitly rejected by strict native mode.
Direct modules currently have no separate global constants: typed literal
materialization uses function-local instructions. General structured globals,
universal lowering, a Go retained backend and legacy retirement remain open.

## Renderer and GC/escape

`TJ_COMPILER_TARGET_FAST_RENDER=0` selects the original retained renderer;
`1` selects the TJ span renderer; `2` (default) selects a compiler-only
bounds-checked generic span formatter for common fixed instruction shapes.
Variable operand lists use the TJ span renderer with scratch storage. The
formatter is byte-length aware (including NUL), rejects malformed templates
and out-of-range operands, and has VM parity. Runtime code does not contain
LLVM-specific formatting semantics. The formatter is inaccessible without
`TJ_COMPILER_INTERNALS=1`. Retained records no longer duplicate phi entries.
Expanded specialization clones can use direct typed lowering, with
`TJ_COMPILER_TYPED_CLONES=0` available as a reference switch (strict source
mode rejects disabled clone lowering). Both compiler implementations track
transparent aliases through same-origin repeated private root stores;
conflicting origins and unrecognized uses invalidate the noncapture proof.
This is conservative, not comprehensive alias analysis or universal GC liveness.
The final module still accumulates output strings and joins them once.

## Qualification

Native `TJ_COMPILER_EXTENDED_TYPED=1 TJ_COMPILER_RETAIN_TARGET=1
TJ_COMPILER_REQUIRE_TYPED=1 TJ_COMPILER_REQUIRE_RETAINED=1
TJ_COMPILER_REQUIRE_UNIFIED=1` accepts only verified direct retained modules
with structured signatures/declarations and no textual global or body chunks.
This is a native subset gate, not the mandatory release bootstrap. The latter
still fails at Go Stage 0, whose textual finalizer has not been replaced.
Do not remove or weaken `selfhost/strict-bootstrap.sh` or claim universal
qualification from a self-host compile alone. `--preview` remains required
for packaging before the mandatory strict bootstrap passes.

Run `tests/native_architecture_retained_target.py`, `tests/native_retained_format.py`,
`tests/native_escape_summaries.py` and the GUI lifecycle matrix. The compiler
benchmark `--ablate-target-render` compares original vs optimized retained
serialization with identical output, while `--ablate-retained-target`
compares the direct reference and retained paths. Full retained nightly
qualification and macOS lifecycle confirmation are required before promotion.


<a id="compiler-history-retained-target-preview"></a>

## Historical note: RETAINED_TARGET_PREVIEW

# Retained native target instruction preview

This is not a strict unified release. It builds on Typed Backend Closeout.
Go Stage 0, native runtime/GC, standard libraries and independent executables
are preserved.

## Retained body pipeline

The expanded native SIR renderer now has an opt-in packed target tape. It
stores instruction kind and field-offset columns, and a shared operand field
column; operands and target types use LLVM spelling, not whole instruction
strings. The tape represents labels, comments, loads/stores, allocations,
address arithmetic, arithmetic/comparisons, selects, casts, unary operations,
phi operands, calls, branches, returns and string literal bytes. Entry wrapper
instructions use the same tape. Module call effects, exception edges and
parallel target selection are determined from call-site and block metadata;
phi predecessors are remapped when serializing. Fully direct modules have no
whole-function instruction fragments before this final step. Inserted error
and lock operations are emitted at this step based on the structured plan.
There is still early formatting of module declarations, globals and function
headers; operand names/types are not entirely numeric identities. Hybrid
modules explicitly materialize the tape at the existing compatibility boundary.
The Go reference retains its previous textual module finalizer.

Structured noncapture facts in both compilers now follow transparent widening
and single-static-store traced locals. Unknown operations, return aliases,
multiple stores and unsupported alias shapes fail closed. The existing verified
SIR root placement remains in use. This is not general alias analysis, nor a
complete replacement of legacy escape or GC analysis for hybrid programs.

## Switches and qualification

Native-only `TJ_COMPILER_EXTENDED_TYPED=1 TJ_COMPILER_RETAIN_TARGET=1` enables
retained bodies on the direct module path. `TJ_COMPILER_REQUIRE_TYPED=1`
rejects unsupported source bodies; `TJ_COMPILER_REQUIRE_RETAINED=1` additionally
rejects hybrid modules, nonretained bodies and malformed target tapes. The latter
checks record/operand shapes and label consistency in addition to existing SIR
verification. Stage 0 rejects REQUIRE_RETAINED explicitly; it is not an
implementation of the native retained tape. `TJ_COMPILER_FINAL_TRACE=1` reports
retained target function and instruction counts. `text_imports=0` refers to
whole-module instruction imports, not all preformatted module strings.

Use `tests/native_architecture_retained_target.py NATIVE [NATIVE...]` for exact
same-policy IR comparison across -O2/-O3/-Os, workers, packed IR and writer
settings, hybrid parity, GC stress and strict negative tests. The writer option
intentionally changes runtime policy; compare like with like.
Use `bench/native_phase6_compiler_bench.py C C --ablate-retained-target` for
same-binary comparison. This switch forces identical IR. Full-source retained
body bootstrap should compare emitted IR and linked binaries from native
compiler and its rebuilt copy. Full strict unified release and ordinary
non-preview packaging still reject the remaining textual backend dependencies.

The tape is experimental and not the default: storage and rendering cost need
optimization, universal lowering is incomplete, and the Go target tape and
fully structured declarations/headers are not implemented. Do not relax the
strict release gate based only on self-host body coverage.


<a id="compiler-history-root-liveness-preview"></a>

## Historical note: ROOT_LIVENESS_PREVIEW

# Experimental root liveness preview

This source archive includes Stage 0 and self-hosted local root compaction and backward local-root liveness. Both flags are opt-in; `TJ_ROOT_LIVENESS=1` also enables compaction. Existing conservative SSA/aggregate roots and runtime ABI remain unchanged. General managed-object escape analysis and stack allocation are NOT implemented. Linux concurrency timeout cause and comprehensive leak coverage remain unresolved.

Build from a fresh extraction:

```
go test ./...
go build -o tjc ./cmd/tjc
TJ_PRECISE_ROOTS=1 TJ_ROOT_LIVENESS=1 sh selfhost/bootstrap.sh
python3 tests/native_root_liveness.py
python3 bench/native_root_compaction_bench.py
TJ_PRECISE_ROOTS=1 TJ_ROOT_LIVENESS=1 TJ_SANITIZER_STRESS_EVERY=1 TJ_SANITIZER_FIXTURES=native_local_roots_test sh scripts/test/test-native-sanitizers.sh all
```

The new differential script requires positive evidence of dead-root clears when enabled, zero clears when disabled, and identical output under forced GC at intervals 1 and 10. On Linux the current Stage 0 and O1 self-hosted Stage 2 passed all eight executions; see verification/liveness-differential-current.log. The fixture applications were linked at O3. Full O3 liveness bootstrap, full liveness sanitizer matrix and liveness performance measurements are not certified by this preview. Historical roots-* logs concern root compaction, not the newer root-clearing pass. The compaction benchmark measures compaction alone. All previous logs are historical unless explicitly identified as current. The archive contains source only, not compiler executables.


<a id="compiler-history-shared-index-preview"></a>

## Historical note: SHARED_INDEX_PREVIEW

# Shared occurrence index and multiple-read allocation preview

This revision keeps the existing textual LLVM backend, independent C runtime,
Stage 0 bootstrap, self-hosted Stage 2 compiler and reference bytecode VM.
It does not introduce a new compiler IR or change the runtime ABI.

## Compiler analysis changes

- Each non-scalar function uses one shared identifier occurrence index across
  scalar roundtrip elimination, aggregate replacement, stack-box promotion,
  root compaction and backward local-root liveness. Stage 0 updates exact and
  conservative prefix counts with line edits; the self-hosted implementation
  builds its index lazily and updates counts for changed chunks. Initial prefix
  counts are derived from distinct identifiers rather than from every occurrence.
  The index counts definitions and references conservatively; it is not a full
  structured use-definition graph or an inferred interprocedural escape summary.
- Root compaction only changes numeric slot indices. It therefore preserves the
  identifier index. Root liveness is the last analysis pass and does not require
  updating the index after inserting dead-root stores.
- Liveness uses reusable epoch-tagged arrays and queues, seeds directly from
  indexed local accesses, and emits clear instructions only for touched blocks.
  Unchanged self-hosted IR chunks are no longer split and reconstructed during
  dead-root insertion. Functions without pointer locals bypass local liveness.
  Existing closed CFG checks, local-address proof, and conservative SSA and
  aggregate roots are retained.
- Candidate filtering and direct delimiter searches avoid unnecessary string
  processing in scalar-box and root-compaction analysis.

## Multiple-read aggregate replacement

`TJ_SCALAR_REPLACE=1` now handles a private fresh fixed-size array (1–32
items) stored into a single-assignment local slot followed by 2–32 consecutive
constant-index reads. Every use of the array, local address, loaded alias and
key must be accounted for before any rewrite. The pass accepts a bounded
number of audited unused null constructors between read groups (a self-hosted
lowering detail), retaining their roots and polls. All array element stores and
roots are preserved, along with every existing GC poll and each original
pointer-result root. No stack-resident managed array header is introduced.

For example:

```tj
fn sumPair(n: int) -> int:
    let a = [n, n + 2]
    return a[0] + a[1]
```

The array and boxed index objects can be eliminated. The backing pointer
buffer is already compiler-private stack storage. Mutation, out-of-range or
dynamic indexes, additional aliases, branch-separated reads, and publication
or unrecognized uses all retain heap allocation. The earlier single-read
alias-chain optimization remains supported. Multiple-read alias chains and
controlled mutation are not yet implemented.

## Build and tests

Run from the repository root:

```sh
go test ./...
go build -o tjc ./cmd/tjc
env TJ_PRECISE_ROOTS=1 TJ_ROOT_LIVENESS=1 TJ_STACK_BOXES=1 TJ_SCALAR_REPLACE=1 \
    sh selfhost/bootstrap.sh
python3 tests/native_ir_index.py
python3 tests/native_root_liveness.py
python3 tests/native_allocation_escape.py
python3 tests/native_multiple_reads.py
python3 tests/native_parallel_detection.py
python3 bench/native_multiple_reads_bench.py
python3 bench/compiler_phase_bench.py --mode baseline --mode all --trials 3 --timeout 300
```

For focused sanitizer checks, use the same four flags and:

```sh
env TJ_PRECISE_ROOTS=1 TJ_ROOT_LIVENESS=1 TJ_STACK_BOXES=1 TJ_SCALAR_REPLACE=1 \
    TJ_SANITIZER_STRESS_EVERY=1 \
    TJ_SANITIZER_FIXTURES='native_multiple_reads_test native_local_roots_test' \
    sh scripts/test/test-native-sanitizers.sh all
```

On supported Linux toolchains, add `TJ_SANITIZER_LEAKS=1`. Apple's Clang does
not support LeakSanitizer on macOS. The fixture verifies the new optimization
under forced GC, including loop-local arrays, pointer-valued elements, repeated
indexes, two independent arrays in one function, and six negative cases.

See `verification/reuse-summary.md` (generated evidence, not in the source archive) for
measured results and remaining limitations. The four optional optimization
flags remain opt-in. General interprocedural escape inference, pointer-
containing managed stack objects, and class/structure scalar replacement are
outside this revision's scope. The bytecode VM remains as a semantic reference.


<a id="compiler-history-stage0-retained-module-preview"></a>

## Historical note: STAGE0_RETAINED_MODULE_PREVIEW

# Stage 0 retained module preview

This revision keeps Go Stage 0 maintained and in-tree. The independent native
runtime, GC, math and BitTorrent implementations are unchanged from R2.

## Implemented

- Stage 0 retained target sink: closed instruction templates, operand fields,
  calls, labels and phi operands are produced directly from verified typed IR.
- Structured runtime declaration registry, function headers and entry wrapper.
- Module-wide call effects, parallel call rewriting and pending-error edges
  constructed as target records. The finalizer validates call signatures and
  real CFG predecessors before serializing; no intermediate LLVM instruction
  text is imported on the strict retained path.
- Batched reachability/last-use proof for root shortening in both compilers,
  with independent per-clear verification and unchanged conservative limits.
- Closed-module noncapture dependency resolution for retained compilation
  (strict or finalization trace), including transitive invalidation and closed
  recursion. These are qualification summaries; general alias/escape-driven
  stack allocation is not implemented.
- Checked generated finally-result slots, mixed scalar widening and byte
  constructors, and expanded object schema capacity (256 fields).
- Strict bootstrap through Go Stage 0 and two native generations with exact
  IR and normalized native-binary comparison. `--selfhost-only` is deliberately
  not release qualification.

## Usage

`sh selfhost/strict-bootstrap.sh --selfhost-only` tests the strict self-host
chain. `sh selfhost/strict-bootstrap.sh` also audits all shipped source entry
points, and rejects release while strict execution qualification is incomplete.
`python3 tests/native_strict_coverage.py ./tjc ./tjc-stage2-rebuilt --report-json coverage.json`
records all accepted and rejected entry points. It exits nonzero on any failure.

Strict retained compilation requires extended typed optimization (-O2, -O3,
-Os), `TJ_COMPILER_RETAIN_TARGET=1`, `TJ_COMPILER_REQUIRE_TYPED=1`,
`TJ_COMPILER_REQUIRE_RETAINED=1`, `TJ_COMPILER_REQUIRE_UNIFIED=1`, and
`TJ_COMPILER_DIRECT_MODULE=1`. Stage 0 retained mode is fail-closed even when
not explicitly requiring unified lowering. The ordinary default remains the
qualified compatibility path; native expanded/retained hybrid mode remains
available for compatibility testing. Do not equate a hybrid nightly pass
with strict-mode qualification.

## Remaining limitations

General global declarations and executable module statements, several interface
and callable constructs, and some control-flow shapes still reject strict
lowering. The self-host module has zero general global declarations. The
retained target fields include textual operand spellings (not preformatted
instruction lines); the entire language does not yet share one numeric
operand/type arena. GC root placement and noncapture analysis are still
conservative and bounded. The legacy backend remains available and is not
retired. Packaging a release requires the full gate; development packaging
requires `--preview`. The strict source-emission audit does not execute all
accepted modules and cannot certify their complete GC or language semantics.


<a id="compiler-history-strict-cfg-preview"></a>

## Historical note: STRICT_CFG_PREVIEW

# Strict control-flow and dynamic-map preview

Baseline: `tj-src-stage0-retained-module-preview.zip`. This development
revision preserves the Go seed compiler, the independent native runtime/GC,
all 265 source entry points and the fail-closed release gate.

## Implemented in both compiler sources

- Managed dynamic (`any`) map key types pass through the existing verified
  storage, index, mutation and runtime call paths. The existing map runtime
  still distinguishes an integer key from a floating-point key; contextual
  coercion is used only when the checked map key type calls for it.
- A try/catch exit always creates a continuation in the enclosing handler
  region, even when only one branch survives. A throw after a try/catch
  cannot inherit the completed try's handler through its block identity.
- Generated unreachable blocks (such as a loop post following a break) are
  removed only when the ordinary CFG verifier reports unreachable blocks.
  The pass rebuilds dense SSA definitions, remaps predecessor IDs and phi
  operands and independently verifies the resulting graph before publishing.
  It does not fold conditions or relax root, safepoint or dominance checks.
- Strict corpus auditing clears inherited TJ environment overrides, requires
  explicit retained-path evidence (`text_imports=0 legacy_escape=0`), and
  supports an exact expected corpus count. The focused strict execution
  suite checks exact stdout in both GC modes, with stress disabled and every
  ten allocations. Neither test permits compatibility fallback.

## Local Linux qualification

| Compiler | Previous macOS strict emissions | Local strict emissions |
| --- | ---: | ---: |
| Go Stage 0 | 219/265 | 226/265 |
| Rebuilt native TJ Stage 2 | 220/265 | 227/265 |

The updated Stage 1 and rebuilt Stage 2 native compilers passed the same
227 source entries. The strict Stage 2 self-host chain produced identical
LLVM IR and byte-for-byte identical native binaries on the local Linux host.
Go Stage 0 and rebuilt Stage 2 passed the seven focused cases at O3, 28 runs
per compiler (56 total), with exact stdout and zero exit status. The initial
Stage 1 also passed the 28 focused runs. Go package
unit tests passed. This local comparison with the previous macOS report is
source-entry coverage, not a performance comparison.

Recovered entries: `af_numeric_map_key_test`, `native_escape_summary_test`,
`native_cancel_wait_test`, `native_cancel_sync_test`,
`native_lightweight_tasks_test`, `af_unicode_iteration_test`,
`language_control_test` (all in `examples/`).

## Reproduce on macOS/Linux

From the extracted source directory:

```sh
bash scripts/test/test-strict-cfg.sh
```

This builds the strict Go/native bootstrap chain in `verification/strict-cfg`,
compares stage-2 and rebuilt IR and normalized binaries, then runs the exact
265-entry audit and focused execution suite. Reports are written to
`verification/strict-cfg/strict-coverage.json` and `strict-cfg.json`; test
logs and status files are in the same directory. A nonzero status for the
corpus is expected while unresolved lowering exists. The ordinary compilers
at the source root are not overwritten.

## Remaining release blockers

The local strict corpus still has 39 Go and 38 native failures, concentrated
in callable/interface and generic constraint lowering, callable-dependent
web and GUI modules, tuple/sum constructs, static/super calls and executable
module statements. Complete structured root/escape coverage, IR lifetime
optimization and retirement of the legacy backend remain unfinished.
Full strict execution qualification, including platform and sanitizer
coverage, remains mandatory. The legacy compatibility backend is not used
by these focused qualification commands but is still present in the tree.


<a id="compiler-history-strict-dispatch-preview"></a>

## Historical note: STRICT_DISPATCH_PREVIEW

# Strict retained dispatch and corpus preview

Baseline: `tj-src-strict-cfg-preview.zip`. The Go seed compiler is retained in-tree. The independent C runtime and garbage collector are unchanged. The source audit remains fixed at 265 entries; no entry has been dropped.

## Implementation

- Both object registries now represent checked nominal interface/parent relationships. The typed verifier admits widening only along registered subtype edges, not arbitrary pointer casts. Interface dispatch builds a typed CFG with runtime exact-class tests, verified narrowing, rooted receivers/arguments and a checked error edge for invalid receivers.
- Callable wrappers, captures, generic constraints and interface-typed fields/collections can now use these retained operations. The static/super lowering resolves checked method owners, including parent constructor dispatch; emitted static symbols use registered signatures.
- Increase the checked generated type spelling limit to 4096 characters so expanded nested callable/tuple types do not reject valid shipped programs. Fresh bindings for generated enum constructors eliminate Go specialization binding aliasing.
- Retained executable module entry graphs preserve the existing main-then-module statement order. General mutable module-global storage and an unrestricted single numeric operand arena are not certified by this change.
- Update two older allocation-optimization fixtures to require the current out-of-range exception rather than the obsolete silent-zero behavior. Positive and escape checks remain in both fixtures.
- Add a Go verifier test for checked nominal widening and rejection of unrelated object types.

## Qualification and reproduction

```sh
bash scripts/test/test-strict-cfg.sh
```

The command rebuilds and verifies the strict native bootstrap, audits exactly 265 entries for each compiler, runs focused CFG and dispatch regressions, additional self-checking fixtures and the live web and desktop suites. It never retries compilation with the compatibility backend. The native GUI harness requires a working desktop on macOS and Xvfb on Linux; the Mac AppKit interactive event cases still require manual qualification. Live web tests require loopback networking and OpenSSL/TLS support.

Reports appear in `verification/strict-cfg/`. The ordinary root compiler binaries are not overwritten. The strict emission audit targets O3; the focused dispatch and CFG drivers also accept explicit `--profiles O2 O3 Os` for additional qualification. The self-check runner uses GC stress every ten allocations by default, every 1000 for the 30,000-key map and parallel GC live-graph scale fixtures. This keeps the large full-GC scaling tests bounded; their exact configuration is recorded in the report. The focused drivers compare exact stdout; the broad self-check runner requires the fixture's existing success sentinel, no failure sentinel and a zero exit code. The GUI and web drivers reuse existing event and protocol assertions.

## Release status

The strict source emission milestone is not a universal proof of program correctness. Strict compilation is supported at optimized profiles; nonoptimized and ordinary compatibility compilation still exist. The remaining architectural tasks include a single numeric retained operand/type arena, general global storage, broader GC/alias/escape proofs, memory lifetime optimization, and retirement of the legacy backend only after all regressions pass. Full externally driven BitTorrent/CLI/network and sanitizer qualification, broader optimization/GC configurations, and this revision's macOS run remain outstanding. `selfhost/strict-bootstrap.sh` still refuses to issue a full release certificate. `--selfhost-only` remains a narrower reproducibility check.


<a id="compiler-history-structured-ir-preview"></a>

## Historical note: STRUCTURED_IR_PREVIEW

# Compiler architecture preview (phases 2 and 3 native progress)

This revision introduces a structured scalar IR alongside the reference LLVM
emitter. It is an incremental compiler architecture preview, not a complete
replacement of the existing backend. The C runtime and its embedded copy include allocation-free guarded integer division and remainder helpers; the bytecode VM remains available but is not a native release gate.

## Configuration

Use `tjc build file.tj -O2 -o app` or `tjc emit-ir file.tj -O2 -o app.ll`.
The explicit optimization profile takes precedence over legacy per-pass
configuration. Omitting the profile intentionally preserves legacy behavior
(the defaults have not yet been changed to `-O2`).

| Profile | Policy |
| --- | --- |
| `-O0` | Disable optional native IR optimization; retain type-aware lowering and required GC machinery. |
| `-O1` | Existing basic native IR optimization. |
| `-O2` | Add structured scalar lowering, root compaction/liveness, stack boxes and aggregate replacement. |
| `-O3` | Add conservative interprocedural scalar-box escape optimization. |
| `-Os` | Same TJ IR policy as `-O2`, with LLVM/Clang size optimization during linking. |

Legacy diagnostic switches remain available when no explicit profile is used;
`TJ_STRUCTURED_IR=1` selects just the new lowering in such experiments. Runtime
controls (including GC stress and event backends) are independent. Stage 0 has
historically supported a native-types ablation unavailable in the self-hosted
backend; explicit profiles retain typed lowering in both.

## Repository layout

* `internal/tj/ir/` and `selfhost/ir/`: structured model, verification, indexing
  and lowering foundations; the Go AST adapter remains in `internal/tj/`.
* `scripts/bootstrap/`, `scripts/build/`, `scripts/test/`, `scripts/release/`:
  canonical scripts. Root and selfhost compatibility wrappers remain.
* `runtime/`, `lib/`, `examples/`, `tests/`, `bench/`, `docs/`, `dist/` remain.
* Generated self-hosted combined sources, binaries, LLVM IR, caches and
  verification logs are excluded from the clean source ZIP. Generate combined
  sources via `sh selfhost/build.sh`, or run the bootstrap which does so.
* Historical verification and the removed unused, invalid torrent patch are
  preserved in a separate evidence archive. The active BitTorrent code was not
  replaced by that patch.

## Structured lowering scope

The Go and TJ models use typed instructions, explicit value IDs, typed function
signatures, stack slots, basic blocks, branches, phi nodes, and indexed definition/use
and call locations. The verifier checks types, definitions, dominance, phi edges,
control flow, call signatures and required managed root placement.

Both adapters support integer, float and Boolean scalar functions, structured
while/for loops, nested break/continue, short-circuit operators, direct calls,
scalar-element arrays, array reads, managed parameters/returns and explicit GC
roots. Supported private arrays can be folded into scalar values without an
allocation. Unsupported functions still use the reference lowering (including
most class, struct, map and mutable aggregate operations). General pointer-containing
stack objects and their tracing are not yet implemented.

Native integer division and remainder use guarded helpers: zero divisors yield
zero, and INT64_MIN divided by -1 yields INT64_MIN with zero remainder. Native
floating-point division uses IEEE arithmetic. Both parsers accept *=, /= and %=.
The current tests check numeric compound assignments; comprehensive operand/type
checking and coverage of compound operations on all aggregate forms remain open.
The source-level VM is not the reference for these native arithmetic choices.

## Corrections found during validation

* Stage 0 aggregate compound assignments and self-hosted target/key/RHS
  evaluation order were made consistent and tested with observable side effects.
* The self-hosted model uses typed reads for absent map entries; the verifier
  tests include positive cases and 15 invalid-IR rejection cases.
* The self-hosted legacy private-array optimizer now matches target/key-before-RHS
  code generation, preserving computed-value mutation and its conservative
  fallback checks.
* Canonical combined sources must be regenerated after edits; an earlier
  bootstrap used a stale combined source and was superseded.

## Validation commands

From the extracted source root:

```sh
sh selfhost/bootstrap.sh -O3
sh scripts/test/test-architecture.sh
sh scripts/test/test-language-runtime.sh
sh scripts/test/test-native-reactor.sh
sh scripts/test/test-network-regression.sh protocol
```

The dedicated architecture test checks each explicit profile against conflicting
legacy overrides, verifies the actual structured/fallback LLVM sites, executes
both GC stress intervals in three scheduler configurations, verifies the model,
retests nested loops, interprocedural summaries and computed mutation, and
measures equivalent work while toggling only structured lowering. For timing
comparisons, run benchmarks without other tests running.

Focused sanitizers (legacy diagnostics explicitly isolate the new lowering):

```sh
export TJ_STRUCTURED_IR=1 TJ_PRECISE_ROOTS=1 TJ_ROOT_LIVENESS=1
export TJ_STACK_BOXES=1 TJ_SCALAR_REPLACE=1 TJ_INTERPROCEDURAL_ESCAPE=1
export TJ_SANITIZER_FIXTURES='native_structured_division_test native_structured_managed_test native_structured_scalar_types_test native_nested_loop_control_test'
sh scripts/test/test-native-sanitizers.sh asan
sh scripts/test/test-native-sanitizers.sh tsan
```

These fixtures do not constitute comprehensive sanitizer or network coverage.
The native reactor automatically exercises epoll on Linux and kqueue on macOS
with explicit poll fallback checks. Fresh macOS validation of this revision
must be performed on macOS. See the separate evidence archive for actual
Linux run logs and the scope of each result.


<a id="compiler-history-typed-backend-closeout-preview"></a>

## Historical note: TYPED_BACKEND_CLOSEOUT_PREVIEW

# Typed backend closeout preview

This is a development preview, not a strict unified release. It builds on the
Typed Completion revision. Go Stage 0 remains maintained and the TJ native
runtime, collector, math and networking libraries are unchanged.

## Changes

- Expanded typed source lowering accepts embedded NUL and longer UTF-8
  literals (bounded to 64 KiB of encoded bytes), dynamic equality, verified
  task spawn ABI calls, and managed-return exceptional exits. Bounded CFG
  and statement nesting budgets accommodate the large self-host functions.
- Generated C entry uses direct call and block records for declaration-only
  modules, with explicit root frame, error reporting and exit status.
- Fully direct native modules carry ordered function records, call sites,
  phi predecessors, result ABI types and rendered instruction fragments.
  The new finalizer builds its numeric module call graph from the records,
  skips legacy text escape promotion, registers raw declarations by call
  identity, and avoids whole-module LLVM text import. It still keeps
  preformatted instruction fragments and can rewrite their call spelling
  during final output. This is NOT final-only LLVM serialization.
- Single operand traversal constructs conservative typed borrow facts;
  dependency edges are deduplicated in the reverse effect graph. Unsafe or
  unknown alias/escape operations fail closed. No claim of complete alias
  or escape analysis is made.
- Synthetic loop polls are omitted only when every residual CFG cycle is
  covered by an explicit remaining poll or guaranteed post-scalar-call poll.
  Alternate backedges are checked; source/explicit polls are not removed.
- Expanded raw packed writes now honor `TJ_COMPILER_RAW_WRITES=0`.

## Qualification and ablations

`TJ_COMPILER_EXTENDED_TYPED=1` enables the experimental path. `TJ_COMPILER_REQUIRE_TYPED=1`
rejects unsupported source functions, methods, interface dispatch and module
statements. `TJ_COMPILER_DIRECT_MODULE=0` selects the earlier module import
and escape pass; direct metadata and reference module emission must produce
identical LLVM IR. `TJ_COMPILER_COALESCE_POLLS=0` retains synthetic loop polls.
Use `TJ_COMPILER_FINAL_TRACE=1` to inspect function/call coverage and record
import counts. `text_imports=0` counts whole-module instruction imports, not
absence of rendered instruction fragments.

Run `tests/native_architecture_typed_final.py` against both compilers for
strict source lowering, GC-stressed tasks/exception returns, direct/reference
IR parity and scalar poll structure. Run `bench/native_scalar_poll_ablation.py`
for alternating timing/checksum comparisons. `scripts/test/expanded-nightly.sh`
uses explicit compiler wrappers so subprocesses that sanitize environment
variables still exercise expanded mode. Explicit per-test reference settings
are preserved.

## Release status

`selfhost/strict-bootstrap.sh` and normal source packaging remain fail-closed.
The strict source-body milestone is distinct from a full strict bootstrap.
The whole-module `TJ_COMPILER_REQUIRE_UNIFIED` gate still rejects the remaining
preformatted instruction and compatibility finalization path. Interface
and indirect-call/closure forms, executable top-level statements and some
specialized clones are not fully migrated; full structured alias/escape
analysis and final-only LLVM serialization remain mandatory. Do not promote
this preview to release merely because self-host source metadata is 100%.


<a id="compiler-history-unified-backend-preview"></a>

## Historical note: UNIFIED_BACKEND_PREVIEW

# Unified backend preview

This revision expands verified structured lowering in both the maintained Go Stage 0
compiler and native TJ compiler. The default remains the qualified hybrid backend.
Use `TJ_COMPILER_EXTENDED_TYPED=1` with `-O2`, `-O3` or `-Os` to enable experimental
expanded lowering. `TJ_COMPILER_REQUIRE_TYPED=1` additionally rejects unsupported
source function/method bodies, interface dispatch and executable module statements;
it requires expanded lowering and an advanced optimization profile. This is not a
whole-module instruction-coverage assertion: synthetic entry wrappers, generated
clones and LLVM finalization may still use compatibility processing.

## Instruction model

New verified operations: runtime.call, unbox, widen, packed.raw, string.binary,
error.pending, error.take, error.raise, type.cast. Runtime signatures are generated
from runtime/builtins.json, with a closed supported subset and explicit validation
for variadic operations and packed scalar ABI operations. Extended graphs avoid
older optimizers whose opcode assumptions have not yet been generalized. Both
compilers use explicit handler CFG edges for supported catches and throws, with
root-slot operations for managed locals and conservative noncapture facts.
Unknown aliases/escapes fail closed. Uncaught throws in managed-return functions
are an example of a remaining unsupported form.

## Qualification

`python3 scripts/bootstrap/generate-builtins.py --check`

`python3 tests/native_architecture_unified_backend.py ./tjc ./tjc-stage2-rebuilt`

The qualification exercises advanced profiles, full and generational GC stress,
strict source-body rejection, and reference metadata, indexed finalization,
columnar and worker configurations. The runtime is unchanged.

Use `TJ_COMPILER_FINAL_TRACE=1` for direct function and call-site counts and
`TJ_COMPILER_TYPED_COVERAGE=1` for named fallback diagnostics. In a Linux -O3
full-source experiment the expanded path directly supplied metadata for 462 of
639 generated functions and 34,118 of 122,492 calls. A compiler linked from that
expanded output rebuilt identical full-source LLVM IR. These are metadata counts,
not counts of all typed instructions. The default Linux -O2 bootstrap also
reproduced byte-identical IR and binaries.

## Remaining release gates

Unified instruction storage for all constructs, complete typed escape/alias and
GC analysis, typed runtime declaration registration, parallel operations, arena
lifetime management and final-only serialization are unfinished. Legacy lowering
and intermediate LLVM text remain in use; the strict source-body gate does not
prove their absence. Do not retire the reference backend on the basis of these
coverage counts. macOS and full nightly qualification remain required. Go Stage 0,
the independent runtime/GC, math and networking libraries remain supported.

