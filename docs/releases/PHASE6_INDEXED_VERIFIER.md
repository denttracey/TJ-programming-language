# Phase 6 indexed verifier candidate

Separate from the consolidated baseline. The verifier indexes stores by slot, retains the original arena's validated instruction-row identity and the frozen signature instead of building a second type interning arena, and uses bounded epoch marks for repeated root-clear searches. The generated fixed and typed signature functions use length buckets and exact comparisons; returns remain independent mutable arrays. The signature ABI manifest remains the single source of truth.

This is not general unboxed struct storage, complete GC root elimination, or static immutable signature-record pooling. The independent C runtime, Go Stage 0, VM and both collectors are unchanged; Tor remains excluded. The candidate retains the baseline library and test corrections.

Use `bash scripts/test/qualify-consolidated.sh nightly --platform-format` on a clean extracted macOS or Linux tree. Candidate-only signature and verifier checks are included. Run without `--platform-format` when the formatter already matches.

Local optimized-build benchmark: two alternating trials per compiler, full GC, identical candidate selfhost source, exact same IR hashes. Median 15.649 s baseline versus 14.488 s candidate; 227645440 versus 218968064 bytes peak RSS. Preliminary, not a cross-platform release claim.
