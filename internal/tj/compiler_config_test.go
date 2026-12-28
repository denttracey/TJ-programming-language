package tj

import (
	"strings"
	"testing"
)

func TestCompilerProfiles(t *testing.T) {
	t.Setenv("TJ_DISABLE_NATIVE_OPT", "1")
	t.Setenv("TJ_DISABLE_NATIVE_TYPES", "1")
	t.Setenv("TJ_INTERPROCEDURAL_ESCAPE", "1")
	t.Setenv("TJ_UNIFIED_RUNTIME", "1")
	t.Setenv("TJ_PRIVATE_OBJECTS", "1")
	for _, v := range []string{"-O0", "-O1", "-O2", "-O3", "-Os"} {
		c := ConfigForLevel(v)
		if !c.NativeTypes || c.UnifiedRuntime || c.Optimize != (v != "-O0") || c.StructuredIR != (v == "-O2" || v == "-O3" || v == "-Os") || c.Escape != (v == "-O3") || c.PrivateObjects != (v == "-O3") {
			t.Fatalf("%s %+v", v, c)
		}
	}
	legacy := ConfigForLevel("")
	if legacy.NativeTypes || legacy.Optimize || !legacy.Escape || !legacy.UnifiedRuntime || !legacy.PrivateObjects {
		t.Fatalf("legacy: %+v", legacy)
	}
	tokens, e := Lex("fn scalar(a: int, b: int) -> int:\n    return a + b\nfn main():\n    println(scalar(1, 2))\n")
	if e != nil {
		t.Fatal(e)
	}
	p, e := Parse(tokens)
	if e != nil {
		t.Fatal(e)
	}
	for _, v := range []string{"-O0", "-O2"} {
		s, e := LLVMIRWithConfig(p, ConfigForLevel(v))
		if e != nil {
			t.Fatal(e)
		}
		if strings.Contains(s, "%sir.v") != (v == "-O2") {
			t.Fatalf("%s unexpected structured lowering", v)
		}
		if !strings.Contains(s, "@tj_gc_enter") {
			t.Fatal("lost GC support")
		}
	}
}
