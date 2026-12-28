package tj

import (
	"strings"
	"testing"
)

func TestInterproceduralEscapeProof(t *testing.T) {
	// Use exact SSA names; a longer identifier is not an alias of %v1.
	lines := strings.Split(`define ptr @tj_fn_read(ptr %arg0) {
entry:
  %arg.slot0 = alloca ptr
  store ptr %arg0, ptr %arg.slot0
  %v1 = load ptr, ptr %arg.slot0
  %v10 = call ptr @tj_int(i64 7)
  %v2 = call ptr @tj_binary(ptr @operator, ptr %v1, ptr %v10)
  ret ptr %v2`, "\n")
	if !escapeProve(lines, 0, map[string]bool{}) {
		t.Fatal("fresh-result consumer rejected")
	}
	for _, instruction := range []string{
		"ret ptr %v1", "store ptr %v1, ptr %global", "store ptr %v10, ptr %arg.slot0",
		"%v3 = call ptr @tj_unknown(ptr %v1)", "%v3 = call ptr @tj_index(ptr %v10, ptr %v1)",
		"%v3 = call i64 @tj_field_int(ptr %v1, ptr @field)",
		"%v3 = call ptr @tj_task_spawn(ptr @tj_fn_worker, ptr %v1, i32 0)",
		"%v3 = call ptr @tj_binary(ptr @operator, ptr %v1, ptr %v1)",
	} {
		if escapeProve(append(append([]string(nil), lines...), instruction), 0, map[string]bool{}) {
			t.Fatalf("unsafe use accepted: %s", instruction)
		}
	}
}

func TestInterproceduralEscapeFixture(t *testing.T) {
	t.Setenv("TJ_DISABLE_NATIVE_OPT", "0")
	t.Setenv("TJ_DISABLE_NATIVE_TYPES", "0")
	t.Setenv("TJ_STACK_BOXES", "1")
	t.Setenv("TJ_PRECISE_ROOTS", "1")
	t.Setenv("TJ_ROOT_LIVENESS", "1")
	t.Setenv("TJ_SCALAR_REPLACE", "1")
	t.Setenv("TJ_INTERPROCEDURAL_ESCAPE", "1")
	ir := compileAllocationFixture(t, "../../examples/native_escape_summary_test.tj")
	for _, name := range []string{"callAlias", "callCycle", "callRecursive", "callInt", "callDeep", "callForward", "callFloat", "callBool", "callFresh", "callLookup", "callMixed"} {
		f := allocationFunction(t, ir, name)
		if strings.Count(f, "call void @tj_scalar_stack_") != 1 {
			t.Fatalf("expected one promoted box in %s:\n%s", name, f)
		}
	}
	for _, name := range []string{"callRetain", "callUnknown", "callUnsafeRecursive", "callAliasRetain", "callReturned", "callPublish", "callString", "callLookupAlias"} {
		f := allocationFunction(t, ir, name)
		if strings.Contains(f, "call void @tj_scalar_stack_") {
			t.Fatalf("unexpected promotion in %s:\n%s", name, f)
		}
	}
	mixed := allocationFunction(t, ir, "callMixed")
	if strings.Count(mixed, "call ptr @tj_int(") != 1 {
		t.Fatal("escaping mixed parameter lost its heap allocation")
	}
	for _, flag := range []string{"TJ_INTERPROCEDURAL_ESCAPE", "TJ_STACK_BOXES", "TJ_DISABLE_NATIVE_OPT"} {
		t.Run(flag, func(t *testing.T) {
			value := "0"
			if flag == "TJ_DISABLE_NATIVE_OPT" {
				value = "1"
			}
			t.Setenv(flag, value)
			off := compileAllocationFixture(t, "../../examples/native_escape_summary_test.tj")
			if strings.Contains(allocationFunction(t, off, "callMixed"), "call void @tj_scalar_stack_") {
				t.Fatal("disabled pass still promoted a box")
			}
		})
	}
}

func TestPrivateAliasEscapeProof(t *testing.T) {
	lines := strings.Split(`define i1 @tj_fn_alias(ptr %arg0) {
entry:
  %arg.slot0 = alloca ptr
  %v2 = alloca ptr
  store ptr %arg0, ptr %arg.slot0
  %v1 = load ptr, ptr %arg.slot0
  store ptr %v1, ptr %v2
  %v3 = load ptr, ptr %v2
  %v4 = call i1 @tj_unbox_bool(ptr %v3)
  ret i1 %v4`, "\n")
	if !escapeProve(lines, 0, map[string]bool{}) {
		t.Fatal("private alias rejected")
	}
	for _, instruction := range []string{"store ptr %v3, ptr %global", "store ptr %other, ptr %v2", "%v5 = call ptr @tj_unknown(ptr %v2)", "ret ptr %v3"} {
		if escapeProve(append(append([]string(nil), lines...), instruction), 0, map[string]bool{}) {
			t.Fatalf("unsafe alias accepted: %s", instruction)
		}
	}
}
