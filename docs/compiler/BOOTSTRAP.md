# TJ compiler bootstrap

## Current state

- Stage 0: Go compiler (`tjc`).
- Stage 1: `tjc-stage1`, compiled by stage 0 from the TJ-written compiler driver.
- Stage 2: `tjc-stage2`, compiled by stage 1 from the same TJ source.
- Stage-2 self-rebuild: `tjc-stage2-rebuilt`, compiled by stage 2.
- `tjc-stage2` and `tjc-stage2-rebuilt` are byte-identical in the verified Linux build.

## Memory optimization

The previous self-hosted LLVM generator appended every generated line to a single
string. TJ string concatenation allocates a new string and copies the old contents,
so generating a large compiler IR repeatedly recopied the growing output. The
result was quadratic copying and a stage-1 peak of about 3.71 GB, followed by an
OS kill.

The generator now accumulates IR instruction lines and global declarations in
`[]string` chunks. A native `joinStrings([]string, string)` runtime primitive uses
a growable C string buffer to assemble the final output in linear time. The Go
compiler and TJ checker/backend both know this builtin. The generator's other
small string-list joins use the same primitive.

## Reproduce

```sh
sh selfhost/bootstrap.sh
```

The script builds stage 0, regenerates the combined TJ source, builds stage 1,
uses stage 1 to build stage 2, and uses stage 2 to rebuild itself. It compares
the two stage-2 executables byte-for-byte and then compiles/runs class, module,
and hello examples with stage 2. It also runs `selfhost/cli_test.sh` to exercise
the Stage 0 command names, output paths, usage/error statuses, and `run` exit-code
propagation.

## Verified results

- `go test ./...` passed.
- `sh test.sh` passed, including all Go compiler examples and self-hosted lexer,
  parser, checker, LLVM generator, and driver smoke tests.
- `sh selfhost/bootstrap.sh` passed end-to-end.
- Stage 1 built stage 2 successfully.
- Stage 2 rebuilt the compiler and the rebuilt binary was byte-identical.
- Stage 2 compiled and ran `examples/classes.tj`, `examples/modules/main.tj`,
  and `examples/hello.tj`.
- Peak RSS for the full bootstrap script was about 325,496 KB in the tested
  Linux environment, compared with about 3,710,724 KB before the optimization.

## Remaining limitations

The bootstrap is verified for this Linux x86-64 build and tested language subset.
The TJ module loader still lacks `TJ_PATH`, directory `mod.tj`/`index.tj` entry
points, and complete import-cycle diagnostics. The Go stage-0 compiler retains
broader module and diagnostic behavior. Stage 2 also expects the repository root
to be the current working directory because it passes `runtime/tj_runtime.c` to
Clang using a relative path; token formatting and diagnostic output streams are
not byte-for-byte identical to Stage 0. The included native binaries are Linux
x86-64; rebuild stage 0 from source on macOS or another platform.

## Frozen Phase B seed baseline

The local archival tag is `tj-phase-b-final-qualified-20261129` at commit `ffa090cddcaf19ad400c5fd7b0d2971149918ee4`. The preserved source ZIP SHA-256 is `878194a74b3b2e1f8334a44858a8cd238b9ee206dcdbc06ac6220d07d273dcf2`. Its Linux seed SHA-256 is `29ac3eb2892b97527bb350bfd5595ff14eb1d4607f84e7ec56dd912b9f4dcc9b`; the archived macOS seed SHA-256 is `c476b548bb61288a0cb65054f872b7fbf799e6ba383c20031a3d1f9ffc705bad`. Keep seeds outside output paths, verify the hash and use `scripts/bootstrap/from-seed.sh` with the matching platform binary. The archived Git bundle is a local repository snapshot, not a remote release. The new development revision must independently qualify on each target platform. A failed or interrupted test is not a release pass.
