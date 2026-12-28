# Phase 6 typed CFG promotion and cross-block lifetimes (preview)

Based on `phase6-typed-constructor-lifetime-preview`. Stage 0 and the self-hosted compiler remain in-tree; the independent C runtime, collectors, VM and differential tests are unchanged. Tor remains excluded.

## Implementation

* The bounded CFG aggregate promotion recognizes `object.new.scalar` and `field.write.scalar`. It uses native scalar frame slots and traced reference slots. Where an identity escapes, it materializes the same representation in the escaping region, without boxing scalar fields. Only direct field use and verified terminating escape regions are eligible; other graphs retain heap objects. The general extended-graph/call-optimizer restrictions remain in force.
* `TJ_COMPILER_CROSS_BLOCK_LIFETIME=1` extends root shortening to fresh definitions in a different dominating loop block. The reachability verifier rejects old-value uses before redefinition, reentry bypassing the definition, and still-live parameters. SSA dominance, immediately following roots and physical slot interference are independently verified. Existing caps remain. All six field/constructor/lifetime switches are off by default.
* The clean-source runner includes the new 3-mode/8-runtime-configuration matrix, default and enabled bootstrap parity, and enabled execution of the existing strict CFG and self-check corpora. The default historical nightly suite is still separately run; enabled selfchecks are not equivalent to all externally driven network, GUI and sanitizer tests with all features enabled.

## Local Linux evidence

* Go tests passed. New typed CFG and cross-block lifetime tests passed on both frontends, with 48 native executions across the default compiler pair and 24 additional executions using the enabled-built self-host compiler. The fixture requests 77 managed allocations in the boxed mode and 65 in the typed modes. The cross-block flag increases the loop's static root clears from 0 to 6. Actual performance timing is not measured.
* Existing typed constructor/lifetime matrix passed 48 executions (83 -> 54 managed allocations). Four structured verifier executions passed under forced full and generational GC, including the new one positive and two negative lifetime graphs per execution.
* Default and all-six-enabled LLVM IR reproducibility passed with locally O0-linked compilers emitting O3 IR. Six existing strict selfcheck fixtures per compiler passed four runtime configurations each (48 executions), with all six features set in the emission environment. Full Linux nightly, optimized binary parity and the full expanded enabled-mode execution suite are not asserted locally.

## Qualification

`bash scripts/test/qualify-consolidated.sh nightly --platform-format` on macOS; `bash scripts/test/qualify-consolidated.sh nightly` on Linux. Review all reports and independently validate manual graphical interaction. The ordinary nightly and enabled focused execution gates are separate and cannot substitute for each other. Do not enable the experimental flags globally before qualification.
