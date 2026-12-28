# macOS bootstrap notes

The bundled `tjc`, `tjc-stage1`, `tjc-stage2`, and `tjc-stage2-rebuilt` files in
older archives are Linux x86-64 executables. Do not run them on Apple Silicon.
This source archive intentionally omits those prebuilt executables.

## Build from source on macOS

From the project directory:

```sh
sh selfhost/bootstrap.sh
```

The bootstrap rebuilds the Go stage-0 compiler for the current Mac, then builds
stage 1 and stage 2 locally. It removes stale stage-1/stage-2 artifacts first,
so a failed rebuild cannot leave an old Linux executable masquerading as the
new output.

The native runtime now uses `posix_spawnp` rather than doing work in a
post-`fork()` child. The spawn argument vector is freed exactly once, after
`posix_spawnp` has consumed it. This avoids a double-free in the earlier
macOS patch that caused the `malloc: pointer being freed was not allocated`
abort during stage 1. The self-hosted driver also suppresses Clang's harmless
module-target override warning.

## Important: stage-0 and self-hosted CLI syntax differ

Stage 0 accepts a subcommand:

```sh
./tjc build examples/hello.tj -o /tmp/hello
```

The self-hosted compiler (stage 1 or stage 2) accepts the input file directly:

```sh
./tjc-stage2 examples/hello.tj /tmp/hello
/tmp/hello
```

Do **not** pass the `build` subcommand to `tjc-stage2` or
`tjc-stage2-rebuilt`.

## Verification

The patched source passed `go test ./...` and the complete
`sh selfhost/bootstrap.sh` on Linux x86-64 in the available test environment.
The macOS-specific build still needs to be run on the target Mac; this
environment cannot execute Apple Silicon Mach-O binaries.
