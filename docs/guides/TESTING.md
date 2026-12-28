# Testing TJ

Run the complete test suite from the repository root:

```sh
go test ./...
sh test.sh
```

`go test ./...` covers the Go front end, type checker, VM/runtime compatibility,
module loading, native LLVM lowering, native runtime APIs, and memory management.

`sh test.sh` regenerates the combined TJ-written compiler sources, builds the
stage-0 CLI, checks and executes the shipped examples, exercises native LLVM
emission/build/run, validates the TJ-written lexer/parser/checker/LLVM generator,
and runs the TJ-written compiler driver end to end. It also checks CLI token
output and failure behavior for invalid programs, file extensions, missing files,
and unsupported commands.

Requirements: Go 1.22+; `clang` is required for native compile/run and self-hosted
LLVM integration checks. The Go unit tests skip compiler-dependent cases when
`clang` is unavailable; `test.sh` reports the self-hosted LLVM assembly check as
skipped, but the full driver integration still requires `clang`.

For the reproducible stage-0 → stage-1 → stage-2 bootstrap and Stage 2 CLI
compatibility suite, run:

```sh
sh selfhost/bootstrap.sh
```

The bootstrap runs `selfhost/cli_test.sh` after building Stage 2. It checks the
five Stage 0 commands, `-o` output, relative and `TJ_PATH` module loading,
`mod.tj`/`index.tj` entry points, complete canonical import-cycle diagnostics,
diamond imports, invocation outside the repository root, and non-zero exit
propagation. It compares Stage 0/Stage 2 token output, checks, runtime output,
stderr, and exit statuses across the shipped examples and an additional generated
corpus of 24 arithmetic programs. Invalid syntax, type, call, and return cases
are checked for matching failure status and stderr routing. The interactive
signup validator is run through both stages and its output is compared. The
bootstrap requires Go, clang, and Python 3. It creates stage
binaries in the repository root; these are build artifacts and should not be
committed.

## Native optimization and cache

The Stage 0 native backend folds constant integer/float/boolean expressions before LLVM emission, compiles with Clang `-O3`, and uses a content-addressed object cache. Set `TJ_CACHE_DIR` to isolate or relocate the cache. Runtime objects are keyed independently from program LLVM objects so separate programs can reuse the same runtime compilation. Link-time dead-section elimination removes unused runtime functions where the platform linker supports it.

### Typed primitive lowering

Stage 0 and Stage 2 use native LLVM `i64`, `double`, and `i1` values for primitive function parameters, primitive return values, and eligible local variables. Stage 2 infers primitive local types from literals, arithmetic, comparisons, and known primitive-returning functions. Assignments and compound assignments update native slots directly. Runtime/dynamic boundaries box values through `tj_int`, `tj_float`, and `tj_bool`, and unbox through the corresponding `tj_unbox_*` helpers. Set `TJ_DISABLE_NATIVE_TYPES=1` to force the Stage-0 legacy pointer ABI for diagnostics or compatibility testing; the bootstrap no longer needs this switch.

The tests `TestNativeTypedPrimitiveLocalsAndParameters` and `TestNativeTypedFloatAndBoolLocals` cover Stage 0. `selfhost/cli_test.sh` additionally checks Stage 2 typed integer, float, and boolean signatures, inferred locals, typed returns, and native execution. `sh selfhost/bootstrap.sh` verifies Stage 0 -> Stage 1 -> Stage 2 -> rebuilt Stage 2 without disabling typed lowering.

## Tiered qualification entry point

The root `test.sh` now dispatches to `scripts/test/run.sh`. Root `test-*.sh`
wrappers were removed; their canonical implementations live in `scripts/test/`.
Python and C fixture drivers remain in `tests/` so imports and relative fixture
paths do not change. Individual canonical scripts remain callable.

```
sh test.sh fast ./tjc ./tjc-stage2-rebuilt
sh test.sh full ./tjc ./tjc-stage2-rebuilt
sh test.sh nightly ./tjc ./tjc-stage2-rebuilt
```

Fast checks generated files, formatting, C warning gates, Go reference tests,
numeric map keys, native ABI and authority/cookies. Full adds compiler/GC,
A–F, math, web, GUI, torrent GUI, propagation and network suites. Nightly adds
focused native ASan/UBSan/TSan, collector qualification, live web sanitizers and
scoreboard JSON. The tiers fail on missing required tools; GUI tests need a
working desktop or supported virtual display. These are selected gates, not
all benchmark/experimental drivers. Legacy VM suite: `sh scripts/test/test.sh`.
Use clang-format 17 (`CLANG_FORMAT` may point to a specific binary) or clangd 17
for the formatting check. The native-only seed bootstrap is described in
`docs/compiler/MAINTAINABILITY_GATE.md`; full reference qualification still
requires Go until retirement is complete.
