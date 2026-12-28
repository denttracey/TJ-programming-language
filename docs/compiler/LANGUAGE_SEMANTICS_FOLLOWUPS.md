# Language correctness before Phase 6 completion

Phase 6 remains open; the correctness preview intentionally changes language behavior. See [the short language spec](../LANGUAGE_SPEC.md).

| Issue | Status |
| --- | --- |
| `let` and parameter rebinding, lexical `:=` | Enforced by both checkers; binding immutability is not deep immutability. |
| Missing returns | Conservative branch/try analysis; loops not proven. |
| Invalid direct index and absent map keys | Checked error; explicit `mapHas`/`mapGet` defaults. Optimized private reads/writes corrected and explicit native error edges added; complete regression qualification remains. |
| Mutable array covariance | Removed; contextual fresh array literals retained. |
| Numeric aliases, string index type, statement boundaries | Canonical aliases and checker/parser rules implemented. More numeric conversions and parser parity remain to qualify. |
| Compound assignments | Parser and lexical declaration fixes included; regression coverage expanded. |
| Text | UTF-8 code-point indexing/length/substrings/find. Length-aware NUL values supported in text operations, files and encoding; external C-string arguments reject NUL. Generated Unicode 15.1.0 classification and per-code-point case mappings including casefold; malformed byte policy and external interface completeness still require qualification. |
| Builtins | 169-entry free and receiver registry generates fixed signatures, method dispatch and native declarations. Polymorphic/variadic and special ABI dispatch still handwritten. |
| Runtime source | Canonical C source and enforced embedded-copy check. Whole-runtime formatting not completed. |
| Negative tests | Dedicated Go checker tests and cross-compiler execution/negative harness. |
| Core features | For-each over sequences, concrete checked casts, typed catch and finally implemented. First-class functions/capturing closures, generics, multiple returns, enums/sum types remain open. |
| VM | Retained for differential testing; catch/throw/cleanup parity exercised; full VM service parity remains incomplete. |

Keep Phase 6 open until the user resumes optimization. Validate the language changes separately, including a full bootstrap, architecture, networking and sanitizer matrices.

The source-tree migration replaces legacy optional lookups with explicit defaults, migrates examples to the current APIs, and adds `tests/check_source_tree.py` to check both compilers against every shipped source entry point. See `PHASE6_SOURCE_TREE_MIGRATION_PREVIEW.md`.

## Typed-results revision

Payload enums and exhaustive match, concrete TorrentResult and DownloadResult, strict parseInt, native wrap arithmetic, and the documented concurrency contract are implemented in the preview. See PHASE6_TYPED_RESULTS_PREVIEW.md. Generic Result/Option, closures, multiple returns, remaining sparse state migration and complete qualification stay open. Phase 6 is not closed.

### Typed numeric aggregate boundary (new reproducer)

`let m: map[float64]string = {1:"one"}` followed by `m[1.0]` can fail
because the runtime key retains its integer tag. Do not globally coerce
erased `map[any]any` keys. Contextual literal construction, typed insertion,
lookup, aliasing and generic aggregate conversions require explicit parity
tests before a broad fix. Direct scalar int-to-float boundaries now have
a dedicated side-effect regression in `examples/af_scalar_widening_test.tj`.
