# Phase 6 critical allocation preview

Based on the macOS-qualified indexed verifier candidate. Go Stage 0, independent native runtime/GC, VM/differential tests and Tor exclusion remain unchanged. This is a development preview, not a release certificate.

## Implemented

- Packed verifier store-site records and epoch reuse in borrow analysis (active).
- `TJ_COMPILER_SCOPE_REUSE=1`: lexical binding-column checkpoints for selected nested scopes. Old copy path remains default.
- `TJ_COMPILER_SIGNATURE_CATALOG=1`: generated typed runtime signature catalog, sealed before workers; shared by ordinary runtime lowering, verification and rendering. Fixed built-in checker and raw dispatch paths remain separate. Not a universal immutable static table.
- `TJ_UNBOXED_FIELDS=1`: atomic scalar sidecar with traced reference slots; typed reads access raw payload, dynamic reads materialize independent boxes. Mixed scalar/reference transitions, compact/noncompact object construction and synchronized access are covered. Objects with no initially scalar fields remain boxed. Constructor and setter input boxing remain; sidecar allocates additional storage. Default remains off because measured churn is slower.
- `TJ_COMPILER_BRANCH_STACK_BOXES=1`: conservative noncapture promotion outside the entry block, with every cyclic block excluded, in both compilers. Existing bounds and interprocedural dependency proof remain. `TJ_COMPILER_STACK_ROOT_ELISION=1` also enables exact redundant root-mirror removal in Go Stage 0. No general GC frame contraction or unrestricted lifetime proof.

## Qualification

Run `bash scripts/test/qualify-consolidated.sh nightly --platform-format` on macOS or Linux. It performs a fresh optimized bootstrap, nightly tests and experimental matrices. `tests/native_critical_allocations.py` checks 16 white-box field configurations, 8 branch proof executions, 16 actual managed parallel executions and 16 scope/catalog/worker IR comparisons. Signature dispatch now verifies the sealed typed catalog against all manifest signatures. These do not substitute for complete platform qualification.

To profile one experimental mode without changing the workload, use the same new compiler twice with `bench/native_phase6_compiler_bench.py`, `--critical-ablation scope|catalog|both|fields`, `--compiler-source selfhost/compiler_driver.tj`, `--trials 5 --workers 1 --collector full --finalization-trace --profile-memory --report-json <path>`. The comparison forces identical IR. Do not use this option together with unrelated ablations for attribution.

Remaining critical work: direct raw constructors/setters and scalar replacement, complete interprocedural root/escape analysis, immutable records for remaining signature paths, indexed rendering and RSS investigation on macOS, full Linux and macOS candidate qualification. No default GC or dynamic array policy change.
