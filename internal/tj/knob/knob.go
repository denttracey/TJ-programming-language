// Package knob defines the environment settings interpreted by the Go compiler, driver, and VM.
package knob

import "os"

// Key identifies a setting. Keep environment spellings in specs.
type Key uint8

const (
	BuildScriptsRoot Key = iota
	CacheDir
	CacheMaxMB
	CallConstants
	CallInline
	CallSpecialize
	CompilerBackend
	CompilerBranchStackBoxes
	CompilerClassNullReuse
	CompilerCoalescePolls
	CompilerCompactTarget
	CompilerCrossBlockLifetime
	CompilerDirectFields
	CompilerDirectMetadata
	CompilerExtendedTyped
	CompilerFastWriter
	CompilerFinalTrace
	CompilerIntBoxForward
	CompilerInternals
	CompilerLoopRootLifetime
	CompilerNativeAggregateABI
	CompilerNativeAggregateMutation
	CompilerNativeAggregateRefs
	CompilerPrivateAggregateCalls
	CompilerRawFormatSpan
	CompilerRawRefIndex
	CompilerRawWrites
	CompilerRequireRetained
	CompilerRequireTyped
	CompilerRequireUnified
	CompilerRootAliasElision
	CompilerRetainedStackBoxes
	CompilerRetainTarget
	CompilerScalarConstructorIR
	CompilerScalarFieldIR
	CompilerStackRootElision
	CompilerTypedCoverage
	CompilerTypedMutable
	CompilerTypeDecode
	CompilerUnboxedArrays
	DisableNativeOpt
	DisableNativeTypes
	GoCompilerProfile
	HTTPUserAgent
	InferScalarLocals
	InterproceduralEscape
	NativeLTO
	NativePackedProfile
	Path
	PreciseRoots
	PrivateObjects
	RootLiveness
	ScalarReplace
	StackBoxes
	StructuredIR
	StructuredSummaries
	UnifiedRuntime
	keyCount
)

var specs = [keyCount]struct{ name, purpose string }{
	BuildScriptsRoot:                {"TJ_BUILD_SCRIPTS_ROOT", "Absolute fallback root for dist/scripts/link-native.sh; never overrides an installation."},
	CacheDir:                        {"TJ_CACHE_DIR", "Absolute root of the native object cache."},
	CacheMaxMB:                      {"TJ_CACHE_MAX_MB", "Native cache size cap in MiB (0 disables eviction)."},
	CallConstants:                   {"TJ_CALL_CONSTANTS", "Legacy per-pass switch, honored only when no -O level is given."},
	CallInline:                      {"TJ_CALL_INLINE", "Legacy per-pass switch, honored only when no -O level is given."},
	CallSpecialize:                  {"TJ_CALL_SPECIALIZE", "Legacy per-pass switch, honored only when no -O level is given."},
	CompilerBackend:                 {"TJ_COMPILER_BACKEND", "Backend selector: strict (default) or reference."},
	CompilerBranchStackBoxes:        {"TJ_COMPILER_BRANCH_STACK_BOXES", "Stack-box promotion across branches (1 enables)."},
	CompilerClassNullReuse:          {"TJ_COMPILER_CLASS_NULL_REUSE", "Share null constants during class initialization (1 enables)."},
	CompilerCoalescePolls:           {"TJ_COMPILER_COALESCE_POLLS", "Coalesce loop GC polls (0 disables)."},
	CompilerCompactTarget:           {"TJ_COMPILER_COMPACT_TARGET", "Compact target emission (0 disables)."},
	CompilerCrossBlockLifetime:      {"TJ_COMPILER_CROSS_BLOCK_LIFETIME", "Cross-block root lifetime analysis (fresh roots by default; 0 disables, 1 enables broader proof)."},
	CompilerDirectFields:            {"TJ_COMPILER_DIRECT_FIELDS", "Direct field access in retained lowering (1 enables)."},
	CompilerDirectMetadata:          {"TJ_COMPILER_DIRECT_METADATA", "Direct runtime-call metadata in structured lowering (0 disables)."},
	CompilerExtendedTyped:           {"TJ_COMPILER_EXTENDED_TYPED", "Extended typed lowering path (1 enables; always on in the strict backend)."},
	CompilerFastWriter:              {"TJ_COMPILER_FAST_WRITER", "Fast IR writer selection."},
	CompilerFinalTrace:              {"TJ_COMPILER_FINAL_TRACE", "Trace final IR emission (1 enables)."},
	CompilerIntBoxForward:           {"TJ_COMPILER_INT_BOX_FORWARD", "Forward nonescaping integer box/unbox pairs (1 enables)."},
	CompilerInternals:               {"TJ_COMPILER_INTERNALS", "Allow compiler-internal built-ins in source (1 enables; self-hosted compiler and tests)."},
	CompilerLoopRootLifetime:        {"TJ_COMPILER_LOOP_ROOT_LIFETIME", "Loop-local root lifetime analysis (fresh roots by default; 0 disables, 1 enables broader proof)."},
	CompilerNativeAggregateABI:      {"TJ_COMPILER_NATIVE_AGGREGATE_ABI", "Native aggregate call ABI (1 enables)."},
	CompilerNativeAggregateMutation: {"TJ_COMPILER_NATIVE_AGGREGATE_MUTATION", "Native aggregate mutation lowering (1 enables)."},
	CompilerNativeAggregateRefs:     {"TJ_COMPILER_NATIVE_AGGREGATE_REFS", "Native aggregate reference passing (1 enables)."},
	CompilerPrivateAggregateCalls:   {"TJ_COMPILER_PRIVATE_AGGREGATE_CALLS", "Private aggregate call boundaries (1 enables)."},
	CompilerRawFormatSpan:           {"TJ_COMPILER_RAW_FORMAT_SPAN", "Raw format-span lowering."},
	CompilerRawRefIndex:             {"TJ_COMPILER_RAW_REF_INDEX", "Raw managed-reference indexing (default on for strict typed arrays; 0 disables)."},
	CompilerRawWrites:               {"TJ_COMPILER_RAW_WRITES", "Raw scalar write lowering (0 disables)."},
	CompilerRequireRetained:         {"TJ_COMPILER_REQUIRE_RETAINED", "Require retained lowering; fail instead of falling back (1 enables)."},
	CompilerRequireTyped:            {"TJ_COMPILER_REQUIRE_TYPED", "Require typed lowering; fail on untyped fallbacks (1 enables)."},
	CompilerRequireUnified:          {"TJ_COMPILER_REQUIRE_UNIFIED", "Require the unified retained backend; fail instead of falling back (1 enables)."},
	CompilerRootAliasElision:        {"TJ_COMPILER_ROOT_ALIAS_ELISION", "Elide proven same-block widened roots (1 enables)."},
	CompilerRetainedStackBoxes:      {"TJ_COMPILER_RETAINED_STACK_BOXES", "Retained stack-box promotion (0 disables)."},
	CompilerRetainTarget:            {"TJ_COMPILER_RETAIN_TARGET", "Retain the compact target during lowering (1 enables)."},
	CompilerScalarConstructorIR:     {"TJ_COMPILER_SCALAR_CONSTRUCTOR_IR", "Scalar constructor IR (strict default on; 0 disables)."},
	CompilerScalarFieldIR:           {"TJ_COMPILER_SCALAR_FIELD_IR", "Scalar field IR (strict default on; 0 disables)."},
	CompilerStackRootElision:        {"TJ_COMPILER_STACK_ROOT_ELISION", "Stack-root elision (1 enables)."},
	CompilerTypedCoverage:           {"TJ_COMPILER_TYPED_COVERAGE", "Report typed-lowering coverage counters (1 enables)."},
	CompilerTypedMutable:            {"TJ_COMPILER_TYPED_MUTABLE", "Typed mutable managed locals."},
	CompilerTypeDecode:              {"TJ_COMPILER_TYPE_DECODE", "Typed ABI decoding in the checker (experimental)."},
	CompilerUnboxedArrays:           {"TJ_COMPILER_UNBOXED_ARRAYS", "Unboxed array lowering mode."},
	DisableNativeOpt:                {"TJ_DISABLE_NATIVE_OPT", "Legacy per-pass switch, honored only when no -O level is given."},
	DisableNativeTypes:              {"TJ_DISABLE_NATIVE_TYPES", "Legacy per-pass switch, honored only when no -O level is given."},
	GoCompilerProfile:               {"TJ_GO_COMPILER_PROFILE", "Print Go compiler allocation and GC counters when tjc exits (1 enables)."},
	HTTPUserAgent:                   {"TJ_HTTP_USER_AGENT", "User-Agent used by the VM's HTTP built-ins."},
	InferScalarLocals:               {"TJ_INFER_SCALAR_LOCALS", "Infer scalar local types (1 enables)."},
	InterproceduralEscape:           {"TJ_INTERPROCEDURAL_ESCAPE", "Legacy per-pass switch, honored only when no -O level is given."},
	NativeLTO:                       {"TJ_NATIVE_LTO", "Link native programs with LTO (1 enables)."},
	NativePackedProfile:             {"TJ_NATIVE_PACKED_PROFILE", "Packed-profile selection for native builds (0 or 1)."},
	Path:                            {"TJ_PATH", "Extra import search roots (PATH-style list)."},
	PreciseRoots:                    {"TJ_PRECISE_ROOTS", "Legacy per-pass switch, honored only when no -O level is given."},
	PrivateObjects:                  {"TJ_PRIVATE_OBJECTS", "Legacy per-pass switch, honored only when no -O level is given."},
	RootLiveness:                    {"TJ_ROOT_LIVENESS", "Legacy per-pass switch, honored only when no -O level is given."},
	ScalarReplace:                   {"TJ_SCALAR_REPLACE", "Legacy per-pass switch, honored only when no -O level is given."},
	StackBoxes:                      {"TJ_STACK_BOXES", "Legacy per-pass switch, honored only when no -O level is given."},
	StructuredIR:                    {"TJ_STRUCTURED_IR", "Legacy per-pass switch, honored only when no -O level is given."},
	StructuredSummaries:             {"TJ_STRUCTURED_SUMMARIES", "Trace structured effect summaries (1 enables)."},
	UnifiedRuntime:                  {"TJ_UNIFIED_RUNTIME", "Legacy per-pass switch, honored only when no -O level is given."},
}

// Get reads the current process environment, including changes between compilations.
func (k Key) Get() string { return os.Getenv(specs[k].name) }
