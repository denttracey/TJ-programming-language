# TJ self-hosting implementation status

## Bootstrap

The Linux x86-64 bootstrap is verified by `sh selfhost/bootstrap.sh`:

1. Stage 0 (Go) builds Stage 1 from the TJ-written compiler driver.
2. Stage 1 builds Stage 2.
3. Stage 2 rebuilds itself.
4. The Stage 2 and rebuilt executables are compared byte-for-byte.
5. CLI, module, runtime, and Stage 0/Stage 2 differential tests run against Stage 2.

This verification is environment-specific; macOS and Windows bootstrap runs are not claimed by this test run.

## TJ-written compiler

The `selfhost/` directory contains TJ implementations of the lexer, parser, checker,
LLVM generator, and compiler driver. Stage 2 supports the Stage 0 command surface:
`run`, `check`, `tokens`, `emit-ir`, and `build`, including `-o`, module search via
`TJ_PATH`, directory modules (`mod.tj` and `index.tj`), and runtime discovery beside
the compiler executable or through `TJ_RUNTIME`.

The module loader maintains separate active-import and completed-module sets.
It reports a complete canonical import-cycle chain, while allowing shared
dependencies in diamond-shaped graphs.

The native runtime is kept in sync at `runtime/tj_runtime.c` and
`internal/tj/tj_runtime.c.txt`. It provides compiler-driver I/O/process primitives,
interactive `input(prompt)`, `toLower`, and the operations used by generated LLVM.

## Conformance

`selfhost/cli_test.sh` checks CLI behavior, token parity, import cycles, diamond
imports, module lookup, execution from outside the repository, and the interactive
signup program across both stages.

`selfhost/conformance_fuzz.py` deterministically generates 24 arithmetic programs
and compares Stage 0 and Stage 2 token output, check output, runtime output, stderr,
and exit status. It also verifies matching failure statuses and stderr routing for
invalid syntax, type, call, and return programs. This is generated differential
testing, not an exhaustive proof of language equivalence or a coverage-guided fuzzer.

The Stage 2 checker now emits the Stage 0 location and wording for the common
initializer type-mismatch diagnostic. Other diagnostic categories still have
separate implementations and are checked for status and stream behavior rather
than universal byte-for-byte message equivalence.

## Known scope

- The verified bootstrap in this environment is Linux x86-64 only.
- The generated differential corpus is deterministic and bounded; it does not
  replace fuzzing with coverage feedback or exhaustive grammar generation.
- Some less-common checker/parser diagnostics may still differ in wording or
  source-position detail.
- LLVM IR text is an implementation artifact; conformance is judged by compiler
  behavior and generated program output, not identical IR text.
