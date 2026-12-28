# Phase 6: default typed arrays and checked native LTO (preview)

## Changes
- Retain the Go Stage 0 compiler, VM `getEnv` correction, and independent TJ runtime/GC.
- Strict CLI code generation now defaults to contiguous scalar arrays (`[]int`, `[]float64`, `[]bool`). `TJ_COMPILER_UNBOXED_ARRAYS=0` selects the prior boxed lowering. The non-CLI Go library keeps its previous opt-in policy.
- Runtime adaptation of dynamically typed homogeneous arrays remains opt-in (`TJ_UNBOXED_ARRAYS=1`). Checked fallback paths, alias identity, bounds, and locking remain intact.
- Exact-kind native array reads load the scalar payload directly rather than building temporary tagged values.
- Strict Stage 0 and Stage 2 lower initializer-free mutable scalar declarations to the VM's default values (integer zero, floating-point zero, false). The preexisting generated-finally managed-slot rules remain separate.
- `TJ_NATIVE_LTO=1` enables optional full LLVM LTO with checked scalar and packed arena helpers marked always-inline in the runtime bitcode. It uses a separate cache key and requires `ld.lld` on Linux. Ordinary builds are unchanged. Both compiler CLI paths use the shared linker for this mode; it is not a default. macOS LTO remains to be tested.
- The benchmark harness checks the previous archive listing before extracting generated source; it regenerates missing generated source without a misleading unzip warning.

## Qualification
Run `scripts/test/test-phase6-default-arrays.sh` with the prior unboxed-array macOS/Linux report archive and its matching source ZIP, both absolute paths. The harness retains the strict coverage, security, arena, worker and differential tests and adds scalar defaults, default/explicit/boxed array modes, LTO builds, and a same-source optimization-mode benchmark. It records raw logs, JSON, SHA256 and a focused-only status in an uploadable archive.

`tests/native_phase6_optimization_modes.py` benchmarks the Go compiler, native default, boxed codegen, reference renderer, and combined experimental serial/parallel modes. It reports exact per-mode IR hashes and requires same-policy serial/parallel and renderer parity. Cross-backend IR need not match. The benchmark measures emission, not application runtime; the mode comparison does not enable LTO for the compiler binary itself.

## Limits
The local 540-source strict audit, expanded array matrix, and initial single-trial optimization-mode benchmark used the candidate immediately before the optional LTO driver change. The final source passed Go tests, native self-emission parity and focused CLI full-LTO array/arena executions. Final full optimized end-to-end bootstrap, macOS qualification, broader runtime default adaptation, general interprocedural root elimination, and parallel performance improvement remain outstanding. Do not treat the preview as a release certificate. The ordinary worker default stays serial. No Tor code has been added.
