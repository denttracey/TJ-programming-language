# TJ compiler — build, architecture and development rules

## Build and CLI

Requirements: Go 1.22+, Clang/LLVM on PATH, a C toolchain with libffi development headers (e.g. `libffi-dev` on Debian/Ubuntu; the platform SDK or a trusted include path on macOS), and Python 3 for qualification. Current standalone native targets are Linux and macOS. Use a compiler built for your platform; the source ZIP contains no prebuilt compiler. Native applications link the independent C runtime and do not need Go or TJ installed to run.

```sh
go build -o tjc ./cmd/tjc
./tjc check examples/hello.tj
./tjc tokens examples/hello.tj
./tjc emit-ir examples/hello.tj -O3 -o hello.ll
./tjc build examples/hello.tj -O3 -o hello
./hello
./tjc run examples/hello.tj
```

| Command | Meaning |
|---|---|
| `check file.tj` | Parse and check; no native executable |
| `tokens file.tj` | Inspect lexer output |
| `emit-ir file.tj [-o output]` | Emit checked LLVM IR |
| `build file.tj [-o output]` | Link native executable |
| `run file.tj [-O...]` | Build and run a temporary native program with inherited standard streams; build a named executable to pass application arguments |
| `vm-run file.tj` | Stage 0 only; frozen VM reference, no new feature guarantees |

`-O0`, `-O1`, `-O2`, `-O3`, and `-Os` choose explicit profiles. Omission preserves the legacy diagnostic configuration, not permission to use an unsupported native fallback. The normal production native path uses the strict retained backend at every profile. Legacy text finalizers and Go reference modes are differential/diagnostic tools; unsupported strict forms fail closed. The Stage 2 driver also accepts its bootstrap invocation `input.tj [output]` or `input.tj -o output`. Usage errors return 2; compile failures return nonzero. Stage 2 propagates the native program status; Go Stage 0 reports execution errors as status 1.

Imports use source-relative lookup and additional PATH-style `TJ_PATH` roots; omitted suffixes and directory `mod.tj` / `index.tj` entries are supported. The loader detects canonical active-import cycles and shares already loaded dependencies. Diagnostics report source locations where available; common categories agree across compilers, but universal wording parity is not claimed.

## Bootstrap and native recovery

```sh
sh selfhost/build.sh
sh selfhost/bootstrap.sh -O3
```

Stage 0 is Go (`tjc`), Stage 1 is the TJ driver compiled by Stage 0, Stage 2 is Stage 1's compilation of that same source, and rebuilt Stage 2 is Stage 2's self-rebuild. The bootstrap compares Stage 2 and rebuilt LLVM IR and binaries byte-for-byte and runs CLI and representative execution checks. On platforms whose binaries contain nonsemantic metadata, use the platform's established reproducibility normalization; do not accept a mismatch silently. Linux x86-64 reproducibility is verified for this checkpoint. See [testing](TESTING.md) for qualification beyond the bootstrap.

The canonical components in `selfhost/` are concatenated by `scripts/bootstrap/generate.sh` (via `selfhost/build.sh`). Generated `compiler_driver.tj`, `compiler_frontend.tj`, `checker_smoke.tj`, `llvm_smoke.tj`, and `string_methods_smoke.tj` are not shipped sources; regenerate rather than edit them.

Retain a known-good native seed per supported platform with provenance, ABI and SHA-256 recorded. `scripts/bootstrap/from-seed.sh` verifies a supplied digest and compares successive builds; seeds are not in the source ZIP. Native recovery does not retire the Go compiler. Historical Phase B seed reference: tag `tj-phase-b-final-qualified-20261129`, commit `ffa090cddcaf19ad400c5fd7b0d2971149918ee4`; source ZIP SHA-256 `878194a74b3b2e1f8334a44858a8cd238b9ee206dcdbc06ac6220d07d273dcf2`, Linux seed `29ac3eb2892b97527bb350bfd5595ff14eb1d4607f84e7ec56dd912b9f4dcc9b`, macOS seed `c476b548bb61288a0cb65054f872b7fbf799e6ba383c20031a3d1f9ffc705bad`. These identify historical local artifacts, not current release evidence or downloadable binaries.

## Installation assets and cache

The trusted runtime and linker are discovered beside the compiler, then under the adjacent installation library root, with absolute explicit fallbacks (`TJ_RUNTIME`, `TJ_BUILD_SCRIPTS_ROOT`). Never implicitly search project-local installation assets. The linker and its directory chain must be trusted; the toolchain subprocess environment is allowlisted. Native outputs reject unsafe nonregular/symlink destinations and are published transactionally. No shell interpretation of program arguments is required.

Native objects are cached by versioned input/content identities; corrupt or absent blobs are rebuilt, unsafe entries fail. Use an absolute private directory via `TJ_CACHE_DIR` to isolate tests (otherwise the platform cache under `tj/objects`). The Go cache uses `v5/` and shared linker `selfhost-v2/` in the R56 tree; indexes reference digest-named object blobs. `TJ_CACHE_MAX_MB` defaults to 2048, zero disables eviction. Old unused versions and sufficiently old least-recently-used blobs are eligible for cleanup. The cache is not release evidence.

## Compiler architecture

| Source | Responsibility |
|---|---|
| `cmd/tjc` | Go CLI and native build entry point |
| `internal/tj/frontend.go` | Lexing, positions, parser and source AST |
| `internal/tj/check.go` | Types, scopes, calls and statement checking |
| `internal/tj/*_sugar.go`, `template_ast.go`, `class_features.go` | Bounded remaining syntax and declaration transformations |
| `internal/tj/llvm.go`, `internal/tj/ir/` | Native lowering, verification, retained target and linking |
| `selfhost/lexer.tj`, `parser.tj`, `checker.tj` | Independent native frontend; shared reference/ASCII/direct packed syntax |
| `selfhost/ir/`, `llvmgen.tj`, `driver.tj` | Retained target, graph analysis, rendering and native driver |
| `runtime/source/`, `runtime/generated/` | Editable runtime fragments and generated Unicode data |
| `runtime/native_modules/*.json`, `runtime/native_abi_effects.json` | Subsystem-owned signatures and fallibility inputs; generate the flattened `runtime/builtins.json` and both compiler registries |

The strict path lowers checked source to structured native control-flow and typed values. Eligible integer, boolean and floating scalars use LLVM `i8`, `i16`, `i32`, `i64`, `i1` and `double`; managed/dynamic boundaries use the runtime ABI. Native fallible operations have checked error edges and cleanup, including loops and returns. Verified root slots and safepoints preserve managed references; physical root reuse has independent safety checks. Unknown external/indirect calls are conservative. The frozen VM remains separate.

Native-module manifests separate core operations from compiler support,
SQLite, archives, BitTorrent transport, networking, TLS, crypto, math,
filesystem, concurrency, GUI, compression, external C calls and process
services. Run `python3 scripts/bootstrap/generate-builtins.py` after editing
a manifest. The generator produces access checks in both compilers. Simple explicit native imports can stay on the direct packed lexer/parser path; uncertain syntax uses the normal module loader.
Every public native service entry point requires its corresponding
explicit `import "native/<module>"` in each source file. Core primitives
remain implicit; compiler internals still require `TJ_COMPILER_INTERNALS=1`. See [native imports and FFI](LIBRARIES.md#native-imports-and-ffi).

Phase 5 adds a checked, raw byte-buffer span-append ABI and ordinary-mode
coallocation for immutable binary payloads and small mutable buffers.
The span append avoids boxing offsets/counts and constructing temporary
immutable bytes. Phase 4's independently qualified proofs, ablation
switches and differential reference paths remain intact. Retire an ablation
only when equivalent positive, negative and sanitizer coverage exists.
The Phase 5 automatic follow-up enables checked immutable fusion in optimized
structured lowering (not `-O0`). A typed
`dst.extend(bytesSlice(src, offset, count))` or
`dst.extend(src.slice(offset, count))` with a provably typed immutable source
uses an internal checked span-append ABI. A slice immediately decoded to
string is copied directly into the final value. The original slice bounds
error is preserved; receiver and operands evaluate once, in source order.
Three-part string addition and chained byte concatenation fuse when all
operands are typed local names or string literals, never across calls or
unknown field/index reads. The verified raw-call type/arity checks are
identical in both compilers. Verified private fixed-size stack arrays omit
bounds guards for in-range SSA constants; variable or invalid indices
retain the checked path and sink slot. General induction-variable bounds
proofs and repeated immutable-prefix loop builders are not yet implemented.

Phase 6 replaces the finite scalar dispatch table with the libffi ABI bridge
in `runtime/source/42_ffi.inc`. Ordinary foreign calls cross the blocking-worker
boundary with copied arguments; synchronous callbacks use a verified named
handler and reenter the calling mutator. No managed object address is passed
to foreign code. Persistent/asynchronous callbacks and nonstandard aggregate
layouts remain open.

Phase 3 reuses the checked raw integer-index ABI for statically typed
`bytes` and `bytearray` reads. The index remains an unboxed i64; the runtime
uses its nonretaining stack-key fallback and retains synchronization and
bounds checks. Strings, dynamic values and maps retain their existing paths.
At `-O3`, fixed-size scalar-array literals (1–32 elements of int, float or
bool) in the entry block may use native stack storage when all uses are
verified direct typed reads/writes or their private root plumbing. This proof
also runs in bounded extended graphs and straight-line raw graphs; immutable
source aliases resolving to the same SSA owner are permitted. Returning,
publishing, resizing, observing identity, widening, or passing the array
to a call retains the heap representation. Non-entry allocation sites and
unproven aliases remain heap-allocated. Checked bounds, exceptional exits,
polls, and the collector's behavior are preserved; no narrow fixed-width
aggregate support is added.

Phase 4A enables the existing typed scalar constructor and scalar-field
write IR by default for strict CLI builds. Integer, float and bool payloads
use the existing direct-field ABI; typed reads remain unboxed. Mixed
reference fields retain their traced representation, escaped structs retain
their managed identity, and reference/boxed modes can be selected explicitly
with `TJ_COMPILER_SCALAR_CONSTRUCTOR_IR=0` and
`TJ_COMPILER_SCALAR_FIELD_IR=0`. The independent late box-fusion switch
`TJ_COMPILER_DIRECT_FIELDS=1` remains an ablation for boxed IR. Fixed-width
managed fields remain outside the scalar-only language preview.

Phase 4B extends the existing private field/array passes at `-O3`:
non-escaping fresh scalar-only structs can use native frame fields even in
extended graphs, including loop-local construction. For a read-only entry
array literal of one to eight fresh scalar-only structs (one to four fields),
when every element identity has only private root and array-literal uses,
and every raw array lookup has only scalar field reads and roots, project
the fields into checked native stack arrays. Snapshot the field results at
the original array lookup and preserve its existing error edge, downstream
SSA uses, and field/root polls. The proof is bounded to 48 blocks, 384
initial value IDs, eight promotion rounds, and at most 32 projected field
reads per candidate. Mixed-field projections may perform more than one
bounds check at the original lookup; the original checked diagnostic
remains intact. Unsupported aliases, mutable assignments, field mutation,
managed fields, dynamic or retaining calls, global/closure publication,
identity observation and task publication fall back to managed storage.

Phase 4C extends this proof at `-O3` to fresh scalar-only replacements:
at most eight replacement sites, with separate checked native stack
stores for each field. An old element whose only observable use is scalar
field reads retains that lookup's snapshot, even after a replacement.
Growable arrays (including those filled with `push`) can instead retain
their initial distinct heap records and reuse a record on replacement,
using the existing checked raw array lookup and scalar setters. The array
must stay private; initial/pushed/replacement records must be fresh,
distinct and consumed once, with each constructor in its insertion block.
Only typed scalar field reads, roots, length and array live iteration are
admitted; no arbitrary calls, resizes other than fresh append, retaining
uses, element-field writes or identity observation. Reverse CFG walks
from each scalar use reject any path that crosses a replacement before
its defining load, including loop backedges. Thus old references are not
silently changed. The growable proof also handles up to 32 initial
literal records, at most 32 lookup/field-use sites and eight replacement
sites. A narrow `-O2` entry point enables just this growable/managed
replacement proof; the general private stack/CFG passes remain `-O3`.
Both proofs conservatively retain managed storage in functions with
explicit local error successors: splitting a checked operation must not
bypass a catch/finally. Bound checks, RHS evaluation order, original
polls and normal error propagation remain. The bounded proof does not
apply to arbitrary dynamically typed or escaped arrays. No changes to
collector policy, runtime ABI or shared synchronization; scalar stores
continue to use the normal runtime guards.

Phase 4D extends the existing bounded root pass (768 value IDs, 64 blocks):
fresh rooted constructors may die at proven cross-block last uses by
default, including loop instances recreated before the next use. On a
conditional branch, a fresh value defined and immediately rooted in its
predecessor may also be cleared on entry to a single-predecessor,
non-phi arm when its sibling uses the value and the existing verifier
proves no use on the dead arm. No critical-edge splitting or arbitrary
borrowed-reference promotion is attempted. Explicit cross-block mode 0
disables the new proofs; mode 1 retains the broader opt-in proof.
Managed arguments remain rooted across calls and result-root polls;
alias, exceptional and loop paths retain their independently verified
roots. The selfhost pass reuses packed per-worker definition and
predecessor tables.

The bounded private-field pass at -O3 also admits a typed mixed
constructor in extended graphs when its managed fields are never read or
written, and no owner identity escapes. The scalar fields use native
frame storage; unused managed fields have no addressable root slots.
Argument evaluation, existing error edges and safepoints remain, and
observed managed fields or escaping owners retain their prior layout.
Per-invocation typed constructor scratch uses one stack pack sized for
the largest constructor site: the runtime copies the input synchronously
and each site writes its entire active payload. Individual calls retain
separate SSA operands, roots and unique field-address names. No runtime
ABI, collector policy, publication barriers or synchronization changes.

R56 parses canonical generic `Option` / `Result` and nullable types rather than rewriting the full token stream, and parser-owned tuple destructuring and match use existing AST lowering. Canonical enum matching, multiline braces, half-open integer ranges, and elif-only branches are now the language surface. Generic inference uses scoped parsed patterns and bounded declaration-local substitution; complete declaration bodies still have token-template specialization, not fully hygienic AST substitution. Local binding/type IDs and structural pools are active, but textual spellings and mangled ABI identities still exist. Callable/tuple/sum objects use managed layouts. Private aggregate mutation plus fresh aggregate return has an opt-in native ABI for proven eligible straight-line calls, with caller-owned roots for managed outputs; public/indirect and branching cases remain open.

## Maintainability and migration gates

- Preserve Go Stage 0, the native self-host compiler, and the VM. Keep native-only seed recovery as an additional route; retirement requires an explicit owner decision.
- Replace duplicate token transforms incrementally with parser-owned nominal declarations, resolved symbols, tuple/sum/generic/closure/propagation nodes. Remove a legacy transform only after nesting, scoping, composition, cross-module and negative tests pass. Do not add new token rewriting for simple grammar features.
- Continue structural type IDs through checker and backend, including nominal declaration, callable, generic/constraint and tuple/sum identity. Do not introduce parallel unused subsystems or claim complete conversion while consumers still depend on names.
- Keep strict typed IR, root/liveness, effect and safepoint verification fail-closed. Verify exception and loop paths, independent physical root layouts, and differential GC/sanitizer tests before retiring reference passes. Do not change GC/lifetime behavior incidentally.
- Keep the ordered C fragments in `runtime/source/` as editable source. `runtime/tj_runtime.c` and `internal/tj/tj_runtime.c.txt` are generated; use `sh scripts/bootstrap/sync-runtime.sh`. The single translation unit and symbol visibility remain intentional. The formatting baseline is clang-format/clangd 17; the checked source is not normalized silently.
- Generate builtins and Unicode from canonical inputs using `python3 scripts/bootstrap/generate-builtins.py` and `python3 scripts/bootstrap/generate-unicode.py`; corresponding `--check` commands detect drift. Unicode 15.1.0 is pinned.
- Correctness precedes optimization. Continue migration of managed allocations, structural contracts, direct native aggregate calls, graph scratch and compiler parallel admission only as scoped, independently qualified work. Full structural migration, independent worker heaps, formal effect/liveness proof, full native-only portability and release qualification are still open.
- Do not infer performance from code shape alone. Use the reproducible [benchmarks](BENCHMARKS.md); no benchmark is a correctness waiver.

## Compiler environment settings

The Go driver/compiler/VM read named keys in `internal/tj/knob`. The following table is checked against that registry in exact row order and purpose text; other settings belong to the TJ driver, C runtime or linker.

| Variable | Purpose |
|---|---|
| `TJ_BUILD_SCRIPTS_ROOT` | Absolute fallback root for dist/scripts/link-native.sh; never overrides an installation. |
| `TJ_CACHE_DIR` | Absolute root of the native object cache. |
| `TJ_CACHE_MAX_MB` | Native cache size cap in MiB (0 disables eviction). |
| `TJ_CALL_CONSTANTS` | Legacy per-pass switch, honored only when no -O level is given. |
| `TJ_CALL_INLINE` | Legacy per-pass switch, honored only when no -O level is given. |
| `TJ_CALL_SPECIALIZE` | Legacy per-pass switch, honored only when no -O level is given. |
| `TJ_COMPILER_BACKEND` | Backend selector: strict (default) or reference. |
| `TJ_COMPILER_BRANCH_STACK_BOXES` | Stack-box promotion across branches (1 enables). |
| `TJ_COMPILER_CLASS_NULL_REUSE` | Share null constants during class initialization (1 enables). |
| `TJ_COMPILER_COALESCE_POLLS` | Coalesce loop GC polls (0 disables). |
| `TJ_COMPILER_COMPACT_TARGET` | Compact target emission (0 disables). |
| `TJ_COMPILER_CROSS_BLOCK_LIFETIME` | Cross-block root lifetime analysis (fresh roots by default; 0 disables, 1 enables broader proof). |
| `TJ_COMPILER_DIRECT_FIELDS` | Direct field access in retained lowering (1 enables). |
| `TJ_COMPILER_DIRECT_METADATA` | Direct runtime-call metadata in structured lowering (0 disables). |
| `TJ_COMPILER_EXTENDED_TYPED` | Extended typed lowering path (1 enables; always on in the strict backend). |
| `TJ_COMPILER_FAST_WRITER` | Fast IR writer selection. |
| `TJ_COMPILER_FINAL_TRACE` | Trace final IR emission (1 enables). |
| `TJ_COMPILER_INT_BOX_FORWARD` | Forward nonescaping integer box/unbox pairs (1 enables). |
| `TJ_COMPILER_INTERNALS` | Allow compiler-internal built-ins in source (1 enables; self-hosted compiler and tests). |
| `TJ_COMPILER_LOOP_ROOT_LIFETIME` | Loop-local root lifetime analysis (fresh roots by default; 0 disables, 1 enables broader proof). |
| `TJ_COMPILER_NATIVE_AGGREGATE_ABI` | Native aggregate call ABI (1 enables). |
| `TJ_COMPILER_NATIVE_AGGREGATE_MUTATION` | Native aggregate mutation lowering (1 enables). |
| `TJ_COMPILER_NATIVE_AGGREGATE_REFS` | Native aggregate reference passing (1 enables). |
| `TJ_COMPILER_PRIVATE_AGGREGATE_CALLS` | Private aggregate call boundaries (1 enables). |
| `TJ_COMPILER_RAW_FORMAT_SPAN` | Raw format-span lowering. |
| `TJ_COMPILER_RAW_REF_INDEX` | Raw managed-reference indexing (default on for strict typed arrays; 0 disables). |
| `TJ_COMPILER_RAW_WRITES` | Raw scalar write lowering (0 disables). |
| `TJ_COMPILER_REQUIRE_RETAINED` | Require retained lowering; fail instead of falling back (1 enables). |
| `TJ_COMPILER_REQUIRE_TYPED` | Require typed lowering; fail on untyped fallbacks (1 enables). |
| `TJ_COMPILER_REQUIRE_UNIFIED` | Require the unified retained backend; fail instead of falling back (1 enables). |
| `TJ_COMPILER_ROOT_ALIAS_ELISION` | Elide proven same-block widened roots (1 enables). |
| `TJ_COMPILER_RETAINED_STACK_BOXES` | Retained stack-box promotion (0 disables). |
| `TJ_COMPILER_RETAIN_TARGET` | Retain the compact target during lowering (1 enables). |
| `TJ_COMPILER_SCALAR_CONSTRUCTOR_IR` | Scalar constructor IR (strict default on; 0 disables). |
| `TJ_COMPILER_SCALAR_FIELD_IR` | Scalar field IR (strict default on; 0 disables). |
| `TJ_COMPILER_STACK_ROOT_ELISION` | Stack-root elision (1 enables). |
| `TJ_COMPILER_TYPED_COVERAGE` | Report typed-lowering coverage counters (1 enables). |
| `TJ_COMPILER_TYPED_MUTABLE` | Typed mutable managed locals. |
| `TJ_COMPILER_TYPE_DECODE` | Typed ABI decoding in the checker (experimental). |
| `TJ_COMPILER_UNBOXED_ARRAYS` | Unboxed array lowering mode. |
| `TJ_DISABLE_NATIVE_OPT` | Legacy per-pass switch, honored only when no -O level is given. |
| `TJ_DISABLE_NATIVE_TYPES` | Legacy per-pass switch, honored only when no -O level is given. |
| `TJ_GO_COMPILER_PROFILE` | Print Go compiler allocation and GC counters when tjc exits (1 enables). |
| `TJ_HTTP_USER_AGENT` | User-Agent used by the VM's HTTP built-ins. |
| `TJ_INFER_SCALAR_LOCALS` | Infer scalar local types (1 enables). |
| `TJ_INTERPROCEDURAL_ESCAPE` | Legacy per-pass switch, honored only when no -O level is given. |
| `TJ_NATIVE_LTO` | Link native programs with LTO (1 enables). |
| `TJ_NATIVE_PACKED_PROFILE` | Packed-profile selection for native builds (0 or 1). |
| `TJ_PATH` | Extra import search roots (PATH-style list). |
| `TJ_PRECISE_ROOTS` | Legacy per-pass switch, honored only when no -O level is given. |
| `TJ_PRIVATE_OBJECTS` | Legacy per-pass switch, honored only when no -O level is given. |
| `TJ_ROOT_LIVENESS` | Legacy per-pass switch, honored only when no -O level is given. |
| `TJ_SCALAR_REPLACE` | Legacy per-pass switch, honored only when no -O level is given. |
| `TJ_STACK_BOXES` | Legacy per-pass switch, honored only when no -O level is given. |
| `TJ_STRUCTURED_IR` | Legacy per-pass switch, honored only when no -O level is given. |
| `TJ_STRUCTURED_SUMMARIES` | Trace structured effect summaries (1 enables). |
| `TJ_UNIFIED_RUNTIME` | Legacy per-pass switch, honored only when no -O level is given. |

For selfhost qualification use explicit `TJ_COMPILER_BACKEND=strict`, `TJ_COMPILER_WORKERS=1` (or an explicitly tested worker count), and `TJ_COMPILER_FINAL_TRACE=1` for retained-path evidence. `TJ_COMPILER_INTERNALS=1` is reserved for compiler source/tests. `TJ_COMPILER_ASCII_LEXER`, `TJ_COMPILER_PACKED_LEX`, `TJ_COMPILER_PACKED_TOKENS`, and `TJ_COMPILER_FRONTEND_TRACE` select/trace the lexer configurations described in [testing](TESTING.md). The selfhost-only `TJ_COMPILER_R20_FROZEN_RENDER=1` freezes the reference renderer’s arena snapshot in the non-consuming, non-packed path (checked in `selfhost/ir/model.tj`). The optional native graph path uses `TJ_COMPILER_R25_GRAPH=1`; `TJ_COMPILER_PERSISTENT_INDEX=1` validates graph inputs before index reuse. These switches are not general stability promises. Runtime collector settings are in [runtime](RUNTIME.md); `TJ_GUI_BACKEND` is forwarded to the linker on supported platforms. User-program `getEnv` is distinct from the compiler setting registry.
