package tj

import "tjlang/internal/tj/knob"

// CompilerConfig separates compile-time policy from the application's runtime
// environment. Empty level preserves legacy diagnostic settings for comparisons.
// Explicit levels ignore per-pass environment overrides.
type CompilerConfig struct {
	Level                                                                                                              string
	NativeTypes, Optimize, CompactRoots, RootLiveness, StackBoxes, ScalarReplace, Escape, StructuredIR, UnifiedRuntime bool
	CallConstants, CallSpecialize, CallInline, PrivateObjects                                                          bool
}

func ConfigForLevel(level string) CompilerConfig {
	if level == "" {
		on := func(key knob.Key) bool { return key.Get() == "1" }
		return CompilerConfig{NativeTypes: !on(knob.DisableNativeTypes), Optimize: !on(knob.DisableNativeOpt), CompactRoots: on(knob.PreciseRoots) || on(knob.RootLiveness), RootLiveness: on(knob.RootLiveness), StackBoxes: on(knob.StackBoxes), ScalarReplace: on(knob.ScalarReplace), Escape: on(knob.InterproceduralEscape), StructuredIR: on(knob.StructuredIR), UnifiedRuntime: on(knob.UnifiedRuntime), CallConstants: on(knob.CallConstants), CallSpecialize: on(knob.CallSpecialize), CallInline: on(knob.CallInline), PrivateObjects: on(knob.PrivateObjects)}
	}
	c := CompilerConfig{Level: level, NativeTypes: true, Optimize: level != "-O0"}
	if level == "-O2" || level == "-O3" || level == "-Os" {
		c.CompactRoots, c.RootLiveness, c.StackBoxes, c.ScalarReplace, c.StructuredIR = true, true, true, true, true
	}
	c.Escape = level == "-O3"
	c.PrivateObjects = c.Escape
	c.CallConstants, c.CallSpecialize, c.CallInline = c.Escape, c.Escape, c.Escape
	return c
}

func ValidOptimizationLevel(level string) bool {
	switch level {
	case "-O0", "-O1", "-O2", "-O3", "-Os":
		return true
	}
	return false
}

// strictCLI is configured once by the CLI before any compiler workers start.
// The library/reference backend retains diagnostic ablations used by unit tests.
var strictCLI bool

func SelectStrictBackend() { strictCLI = true }

func strictGate(key knob.Key) bool {
	return strictCLI || legacyReferenceFinalize == nil || key.Get() == "1"
}
func directMetadata() bool { return strictCLI || knob.CompilerDirectMetadata.Get() != "0" }
