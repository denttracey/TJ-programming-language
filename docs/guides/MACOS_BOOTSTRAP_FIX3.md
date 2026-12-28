# macOS Apple Silicon bootstrap fix 3

## Root cause

The self-hosted LLVM generator emitted calls to C variadic runtime helpers
for TJ struct literals, class construction, arrays, maps, and print. The
runtime reads these arguments with `va_arg`. The Go-hosted LLVM backend
already avoids these ABI-sensitive calls by packing pointers into arrays and
calling fixed-signature runtime helpers.

The self-hosted backend had not adopted that fixed-ABI path. On Apple arm64,
the struct-construction call reached `tj_struct` with a corrupted string
pointer; the debugger showed `strlen`/`strdup` called from `tj_struct`, with
`tj_fn_parse` as its caller.

## Change

The self-hosted LLVM generator now packs arguments into stack-allocated
pointer arrays and calls the fixed-signature helpers:
- `tj_struct_fixed`
- `tj_array_fixed`
- `tj_map_fixed`
- `tj_print_fixed`

The matching declarations and all self-hosted source copies are synchronized:
`compiler_driver.tj`, `compiler_frontend.tj`, `llvmgen.tj`, and
`llvm_smoke.tj`.

## Verification performed

- `go test ./...` passes.
- Full stage-0 -> stage-1 -> stage-2 -> rebuilt-stage-2 bootstrap passes
  in the available Linux x86-64 test environment.
- Stage-2-generated hello-world, classes, and modules programs execute.

Apple Silicon macOS execution still needs confirmation on the target Mac.
