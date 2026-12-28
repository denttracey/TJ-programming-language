# Native scalar-parallel preview

This checkpoint extends the language runtime preview with elapsed-time cooperative scheduling (1 ms, checked every 64 safepoints), direct native integer/Boolean branch lowering, and compiler-certified heap-free scalar leaf regions. Both compilers use a closed whitelist of local stack operations and integer instructions. Such a region has no managed references or runtime calls; its caller's shadow roots remain registered and stable while it releases the execution token. All other managed code remains cooperative. This is not a concurrent-mutator collector. The interpreter remains cooperative.

The self-hosted compiler automatically chooses a 128 MiB initial collection threshold (ordinary native programs: 8 MiB); environment overrides remain diagnostic options. No manual environment variables are required for normal compilation.

Linux verification in this checkpoint: fresh stage 1/2 compiler builds, identical stage-2 IR and linked binary, automatic compiler profile self-compilation, Go suite, native GC/bytearray/interface/trait regressions, native language/runtime suite, and native parallel test on both stages. Full bootstrap conformance and all networking/GUI tests have not been rerun for this exact checkpoint. macOS verification is pending.

Run `sh selfhost/bootstrap.sh`, `sh scripts/test/test-native-parallel.sh`, and `sh scripts/test/test-language-runtime.sh`. `bench/native_parallel_baseline.tj` accepts an optional per-task iteration count. See `verification/parallel-benchmark.txt` for three runs at each workload size and compiler stage. The `TJ_PARALLEL_TRACE=1` variable enables diagnostics only. The focused test deliberately forces GC; normal execution does not require stress mode.
