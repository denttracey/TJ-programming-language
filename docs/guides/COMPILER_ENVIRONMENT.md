# Go compiler environment settings

The Go driver, compiler and VM read the settings below through named keys in
`internal/tj/knob`. Each read observes the current environment. Call sites
use the same key for a setting across packages. The registry test checks this
table against the compiled registry and inspects direct calls to the Go
environment accessors in production files under `internal` and `cmd`.

| Variable | Purpose |
|---|---|
| `TJ_BUILD_SCRIPTS_ROOT` | Absolute fallback root for dist/scripts/link-native.sh; never overrides an installation. |
| `TJ_CACHE_DIR` | Absolute root of the native object cache. |
| `TJ_CACHE_MAX_MB` | Native cache size cap in MiB (0 disables eviction). |
| `TJ_CALL_CONSTANTS` | Legacy per-pass switch, honored only when no -O level is given. |
| `TJ_CALL_INLINE` | Legacy per-pass switch, honored only when no -O level is given. |
| `TJ_CALL_SPECIALIZE` | Legacy per-pass switch, honored only when no -O level is given. |
| `TJ_COMPILER_BACKEND` | Backend selector: strict (default) or reference. |
| `TJ_COMPILER_BRANCH_STACK_BOXES` | Stack-box promotion across branches (1 enables). |
| `TJ_COMPILER_CLASS_NULL_REUSE` | Share null constants during class initialization (1 enables). |
| `TJ_COMPILER_COALESCE_POLLS` | Coalesce loop GC polls (0 disables). |
| `TJ_COMPILER_COMPACT_TARGET` | Compact target emission (0 disables). |
| `TJ_COMPILER_CROSS_BLOCK_LIFETIME` | Cross-block root lifetime analysis (1 enables). |
| `TJ_COMPILER_DIRECT_FIELDS` | Direct field access in retained lowering (1 enables). |
| `TJ_COMPILER_DIRECT_METADATA` | Direct runtime-call metadata in structured lowering (0 disables). |
| `TJ_COMPILER_EXTENDED_TYPED` | Extended typed lowering path (1 enables; always on in the strict backend). |
| `TJ_COMPILER_FAST_WRITER` | Fast IR writer selection. |
| `TJ_COMPILER_FINAL_TRACE` | Trace final IR emission (1 enables). |
| `TJ_COMPILER_INT_BOX_FORWARD` | Forward nonescaping integer box/unbox pairs (1 enables). |
| `TJ_COMPILER_INTERNALS` | Allow compiler-internal built-ins in source (1 enables; self-hosted compiler and tests). |
| `TJ_COMPILER_LOOP_ROOT_LIFETIME` | Loop-local root lifetime analysis (1 enables). |
| `TJ_COMPILER_NATIVE_AGGREGATE_ABI` | Native aggregate call ABI (1 enables). |
| `TJ_COMPILER_NATIVE_AGGREGATE_MUTATION` | Native aggregate mutation lowering (1 enables). |
| `TJ_COMPILER_NATIVE_AGGREGATE_REFS` | Native aggregate reference passing (1 enables). |
| `TJ_COMPILER_PRIVATE_AGGREGATE_CALLS` | Private aggregate call boundaries (1 enables). |
| `TJ_COMPILER_RAW_FORMAT_SPAN` | Raw format-span lowering. |
| `TJ_COMPILER_RAW_REF_INDEX` | Raw managed-reference indexing mode. |
| `TJ_COMPILER_RAW_WRITES` | Raw scalar write lowering (0 disables). |
| `TJ_COMPILER_REQUIRE_RETAINED` | Require retained lowering; fail instead of falling back (1 enables). |
| `TJ_COMPILER_REQUIRE_TYPED` | Require typed lowering; fail on untyped fallbacks (1 enables). |
| `TJ_COMPILER_REQUIRE_UNIFIED` | Require the unified retained backend; fail instead of falling back (1 enables). |
| `TJ_COMPILER_ROOT_ALIAS_ELISION` | Elide proven same-block widened roots (1 enables). |
| `TJ_COMPILER_RETAINED_STACK_BOXES` | Retained stack-box promotion (0 disables). |
| `TJ_COMPILER_RETAIN_TARGET` | Retain the compact target during lowering (1 enables). |
| `TJ_COMPILER_SCALAR_CONSTRUCTOR_IR` | Scalar constructor IR (1 enables). |
| `TJ_COMPILER_SCALAR_FIELD_IR` | Scalar field IR (1 enables). |
| `TJ_COMPILER_STACK_ROOT_ELISION` | Stack-root elision (1 enables). |
| `TJ_COMPILER_TYPED_COVERAGE` | Report typed-lowering coverage counters (1 enables). |
| `TJ_COMPILER_TYPED_MUTABLE` | Typed mutable managed locals. |
| `TJ_COMPILER_TYPE_DECODE` | Typed ABI decoding in the checker (experimental). |
| `TJ_COMPILER_UNBOXED_ARRAYS` | Unboxed array lowering mode. |
| `TJ_DISABLE_NATIVE_OPT` | Legacy per-pass switch, honored only when no -O level is given. |
| `TJ_DISABLE_NATIVE_TYPES` | Legacy per-pass switch, honored only when no -O level is given. |
| `TJ_GO_COMPILER_PROFILE` | Print Go compiler allocation and GC counters when tjc exits (1 enables). |
| `TJ_HTTP_USER_AGENT` | User-Agent used by the VM's HTTP built-ins. |
| `TJ_INFER_SCALAR_LOCALS` | Infer scalar local types (1 enables). |
| `TJ_INTERPROCEDURAL_ESCAPE` | Legacy per-pass switch, honored only when no -O level is given. |
| `TJ_NATIVE_LTO` | Link native programs with LTO (1 enables). |
| `TJ_NATIVE_PACKED_PROFILE` | Packed-profile selection for native builds (0 or 1). |
| `TJ_PATH` | Extra import search roots (PATH-style list). |
| `TJ_PRECISE_ROOTS` | Legacy per-pass switch, honored only when no -O level is given. |
| `TJ_PRIVATE_OBJECTS` | Legacy per-pass switch, honored only when no -O level is given. |
| `TJ_ROOT_LIVENESS` | Legacy per-pass switch, honored only when no -O level is given. |
| `TJ_SCALAR_REPLACE` | Legacy per-pass switch, honored only when no -O level is given. |
| `TJ_STACK_BOXES` | Legacy per-pass switch, honored only when no -O level is given. |
| `TJ_STRUCTURED_IR` | Legacy per-pass switch, honored only when no -O level is given. |
| `TJ_STRUCTURED_SUMMARIES` | Trace structured effect summaries (1 enables). |
| `TJ_UNIFIED_RUNTIME` | Legacy per-pass switch, honored only when no -O level is given. |

The table covers settings interpreted by Go code. The self-hosted compiler,
C runtime and shell linker also have their own settings. For example,
`TJ_GUI_BACKEND` is forwarded to the linker on Linux. The native toolchain
allowlist controls forwarding separately. The VM's `getEnv` built-in accepts
the variable requested by the running program.

The self-hosted verifier also supports `TJ_COMPILER_PERSISTENT_INDEX=1` with `TJ_COMPILER_R25_GRAPH=1`. It checks the graph inputs before reusing a native index.
