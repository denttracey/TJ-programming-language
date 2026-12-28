# Phase 6 CFG / allocation development preview — 2026-12-01

This source revision retains Go Stage 0, the TJ self-hosted compiler, the VM
in Stage 0, and the standalone C native runtime. It does not change the public
UTF-8 string indexing semantics or add a runtime dependency on Go.

## Changes

- Compiler-internal direct UTF-8 byte length and byte access remove temporary
  bytes objects in the ASCII lexer, symbol validation and LLVM rendering. Raw
  scalar lowering avoids boxing on admitted paths; the ordinary managed
  wrappers and Stage 0 VM remain available. Invalid access still throws.
- Immutable signature records are reused by transformations that do not change
  signatures. The existing numeric packed instruction rows remain in use.
- Private reference-bearing aggregate returns use caller-owned traced output
  slots. Mutable flattened fields are stored in typed local slots (managed
  fields in GC root slots), with copy-back on each supported return. Control
  flow includes branches, loops and early returns. A call is admitted only
  when aggregate identities and supported operations can be proven safe;
  aliased parameters, escaping objects, and reentrant/throwing operations
  conservatively retain the ordinary managed path. This is not a general
  by-reference ABI for all types. The feature is still experimental/opt-in.
- `if true`, `if false`, `while true`, `while false`, literal `for` conditions,
  and break/continue have dedicated execution coverage in both compilers.
- The math library has independent deterministic PRNG state and OS-entropy
  random functions. See `docs/guides/MATH_TJ.md`.
- The memory runtime example now tests division-by-zero exceptions rather than
  an obsolete silent-zero behavior. The old ABI matrix now checks alias call
  sites rather than banning the existence of a multi-argument clone.

## Reproduce qualification

```sh
sh selfhost/bootstrap.sh -O3
mkdir -p verification
python3 tests/native_revision_critical.py ./tjc ./tjc-stage2-rebuilt --report-json verification/revision-critical.json
python3 tests/native_reference_mutable_abi.py ./tjc ./tjc-stage2-rebuilt --report-json verification/reference-mutable-abi.json
python3 tests/native_example_execution.py ./tjc ./tjc-stage2-rebuilt --jobs 2 --report-json verification/example-execution.json
python3 tests/native_example_fixtures.py ./tjc ./tjc-stage2-rebuilt --jobs 2 --report-json verification/example-fixtures.json
```

The example runner requires self-check markers when present, explicitly tests
expected errors and selected demo outputs, and executes standalone programs;
it marks source-only library modules and fixture-dependent cases separately.
The fixture runner executes local networking, real socket and desktop test
suites rather than merely building them. Interactive desktop demos still
require a user/event sequence. On macOS, AppKit interaction requires a desktop
login session. The example sweep is not a proof of all semantics.

Run a paired frozen-input compiler allocation comparison with a previously
bootstrapped native compiler and its original source tree:

```sh
python3 tests/native_allocation_revision.py /path/to/previous/tjc-stage2-rebuilt ./tjc-stage2-rebuilt --source-tree /path/to/previous/tj-src --trials 3 --report-json verification/allocation-revision.json
```

Use a source tree supported by both revisions. The tool separates allocation
site profiling from timed trials and requires within-revision deterministic
IR. Across revisions IR may change (e.g. newly declared builtins). Results are
not a substitute for cross-platform qualification. General boxing elimination,
metadata compression beyond the reused records, and the full enabled-compiler
and production release qualification remain follow-up work.
