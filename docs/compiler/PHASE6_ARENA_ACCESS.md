# Phase 6: packed instruction access preview

This revision is based on the numeric SSA arena/security source release. It includes the two macOS security test-harness corrections (nonblocking accept readiness and private session checkpoint directory). It retains the Go Stage 0 compiler, strict native lowering, and independent TJ GC.

## Implementation

- `compilerPackedAppendRow`: append seven 32-bit words with one validation, reservation, and length publication. ID and type code are signed 32-bit; the remaining fields are unsigned. The numeric row index is returned without a boxed integer in strict native lowering.
- `compilerPackedCopy`: append a checked contiguous span, including self-copy with reallocating growth. Empty spans return 0; malformed source spans return UINT32_MAX. The destination remains unchanged on malformed spans.
- `compilerPackedRowField`: checked direct native integer access, including sign conversion for ID/type.
- `compilerPackedOperand`: combined row and span access; out-of-span indexes return UINT32_MAX, while corrupt backing bounds raise an error.
- Both strict frontends and the Go VM support the ABI. Compiler-private gating remains enabled. Normal programs do not gain unused declarations for the new helpers.
- The runtime guard bypasses immutable and owner-private buffers, orders shared mutable locks, and uses shared read acquisition for field/operand queries. No unrestricted lock removal is used.

## Scope and non-goals

The new operations remove interpreter/compiler wrapper overhead and per-word buffer reservations; they are native ABI calls, not guaranteed LLVM inlined instructions. No new cross-module LTO policy is enabled. Function-local reset/reuse inside a fused worker batch is retained, but persistent ownership across independent tasks is not implemented. General unboxed scalar arrays are not implemented by this compiler-private arena ABI. The existing opt-in root mirror elimination is tested with normal and stress GC; it is not general interprocedural root elimination and remains opt-in.

## Qualification

Use `scripts/test/test-phase6-arena-access.sh BASELINE_REPORT.tar.gz BASELINE_SOURCE.zip` with the arena-security archives. The focused suite tests full bootstrap, strict coverage, deterministic worker output, security and the new packed arena ABI. It uses a frozen baseline source for the compiler benchmark. The native runtime unit verifies overflow, bounds, signed fields, self-copy, sealed sources, retained capacity and ownership-disabled paths. The TJ fixture also exercises both retained backends and the Go VM. Full release certification remains separate.
