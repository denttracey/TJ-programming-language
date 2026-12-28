# Phase 6: private aggregate call expansion (development preview)

Starting revision: `phase6-typed-cfg-lifetime-preview`.

## Representation and safety

`TJ_COMPILER_PRIVATE_AGGREGATE_CALLS=1` admits verified straight-line struct factories and aggregate-returning mutators to the private-object interpreter. Scalar-returning callers can consume a virtual struct returned by a bounded direct-call chain. Scalar and virtual reference fields are stored in the existing private interpreter; returning a struct from a nested expansion preserves its virtual identity, including mutation through aliases. No public/native ABI is changed. Ordinary managed-returning functions still retain their managed calling convention when invoked outside a proven private expansion.

Limits: 32 instructions per admitted callee, three nested expansion levels, 256 instructions of total interpretation, 4096 verified value IDs per graph. Calls to unrecognized callees with virtual arguments, unknown operations, escaping final returns, incompatible types and exhausted budgets reject the rewrite. The original verified graph remains the fallback. Preserve call/field/root polls and verify the output before committing. The existing default accessor path retains its effect-summary gate; the opt-in path performs transactional interpretation of each operation. No general aggregate ABI, arbitrary CFG call expansion, or general ownership type system is claimed.

The virtual interpreter also replaces hash-based value-ID lookup with bounded dense numeric indexing in both implementations. This is a metadata allocation improvement in the private interpreter only; compiler-wide speed or memory improvements have not been measured.

## Qualification

`tests/native_private_aggregate_calls.py` independently toggles typed constructor/write IR and private call expansion, executes full and generational collectors at forced intervals 1 and 5, validates mixed integer/float/Boolean fields, nested aggregate identity, alias mutation, escaping and opaque-call fallback, and compile-only recursive fallback. Inspect IR for absence of aggregate calls/boxes and presence of polls on eliminated paths. Record allocation profiles separately from stress tests.

Local Linux results on the final revision: 16 executions per compiler (Go, default-built self-host, enabled-built self-host); allocations 77/21 for boxed construction with expansion off/on, 43/13 for typed construction with expansion off/on. Previous typed CFG fixture 48/48 executions; six selected enabled strict selfcheck fixtures on two compilers (48 executions). Default and seven-feature enabled self-host LLVM IR pairs each byte-identical, with locally O0-linked bootstrap binaries emitting O3 IR. Not optimized binary certification.

`qualify-consolidated.sh nightly --platform-format` includes separate default and seven-feature bootstrap, full strict source and selfcheck audits, plus independent enabled network, web, GUI, torrent GUI, native/web sanitizer, generational GC, GC tuning and scoreboard gates. Functional integration compiler launchers reapply flags after environment sanitization and default to O3 if no explicit profile is supplied. Explicit profiles are respected; the ordinary O2 scoreboard is not an isolated private-call performance measurement. The default ablation nightly remains separate. No full Linux or macOS enabled integration result is claimed here; only enabled network protocol/manager samples were executed locally. Interactive AppKit is separate.

Go Stage 0, VM differential testing, independent C runtime/GC and exclusion of Tor remain unchanged. Keep all experimental features opt-in. Run the full qualification before changing defaults or considering a release.
