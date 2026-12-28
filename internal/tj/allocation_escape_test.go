package tj

import (
	"os"
	"strings"
	"testing"
)

func allocationFunction(t *testing.T, ir, name string) string {
	t.Helper()
	start := strings.Index(ir, "@tj_fn_"+name+"(")
	if start < 0 {
		t.Fatalf("missing function %s", name)
	}
	// Definitions precede main's call sites in the generated fixtures.
	begin := strings.LastIndex(ir[:start], "\ndefine ")
	if begin < 0 {
		t.Fatalf("missing definition %s", name)
	}
	end := strings.Index(ir[start:], "\n}")
	if end < 0 {
		t.Fatalf("missing body %s", name)
	}
	return ir[begin : start+end]
}

func compileAllocationFixture(t *testing.T, path string) string {
	t.Helper()
	b, e := os.ReadFile(path)
	if e != nil {
		t.Fatal(e)
	}
	toks, e := Lex(string(b))
	if e != nil {
		t.Fatal(e)
	}
	p, e := Parse(toks)
	if e != nil {
		t.Fatal(e)
	}
	ir, e := LLVMIR(p)
	if e != nil {
		t.Fatal(e)
	}
	return ir
}

func TestStackBoxEscapeProof(t *testing.T) {
	base := "  %v21 = call ptr @tj_int(i64 7)\n  %tj.gc.r0 = getelementptr ptr, ptr %tj.gc.roots, i64 0\n  store ptr %v21, ptr %tj.gc.r0\n  call void @tj_gc_poll()\n  %v22 = call i64 @tj_index_int(ptr %array, ptr %v21)\n  call void @tj_gc_poll()\n"
	slots, got := stackBoxes(base)
	if !strings.Contains(slots, "%v21 = alloca [64 x i8], align 16") || !strings.Contains(got, "call void @tj_scalar_stack_int(ptr %v21, i64 7)") || strings.Contains(got, "store ptr %v21") || strings.Count(got, "@tj_gc_poll()") != 2 {
		t.Fatal(slots, got)
	}
	collision := strings.Replace(base, "  %v22 = call", "  %v210 = add i64 1, 2\n  %v22 = call", 1)
	if a, b := stackBoxes(collision); !strings.Contains(a, "%v21 = alloca") || !strings.Contains(b, "%v210 = add") {
		t.Fatal("unrelated LLVM identifier blocked stack promotion")
	}
	for _, tail := range []string{"  ret ptr %v21\n", "  store ptr %v21, ptr %global\n", "  call void @tj_task_spawn(ptr %worker, ptr %v21, i32 0)\n", "  %v23 = call ptr @tj_setindex(ptr %map, ptr %v21, ptr %x)\n", "  %v23 = call i1 @tj_truth(ptr %v21)\n"} {
		if a, b := stackBoxes(base + tail); a != "" || b != base+tail {
			t.Fatalf("accepted escaping/multi-use box: %s", tail)
		}
	}
	for _, consumer := range []string{"call ptr @tj_unknown(ptr %v21)", "call i64 @tj_index_int(ptr %v21, ptr %other)", "call ptr @tj_setindex(ptr %array, ptr %v21, ptr %x)", "call ptr @tj_fn_user(ptr %v21)"} {
		input := strings.Replace(base, "call i64 @tj_index_int(ptr %array, ptr %v21)", consumer, 1)
		if a, b := stackBoxes(input); a != "" || b != input {
			t.Fatalf("accepted unknown/escaping consumer: %s", consumer)
		}
	}
}

func TestAggregateEscapeProof(t *testing.T) {
	// Exercise the legacy optimizer independently of the structured pipeline.
	t.Setenv("TJ_STRUCTURED_IR", "0")
	t.Setenv("TJ_DISABLE_NATIVE_TYPES", "0")
	t.Setenv("TJ_DISABLE_NATIVE_OPT", "0")
	t.Setenv("TJ_STACK_BOXES", "1")
	t.Setenv("TJ_SCALAR_REPLACE", "1")
	t.Setenv("TJ_PRECISE_ROOTS", "1")
	t.Setenv("TJ_ROOT_LIVENESS", "1")
	ir := compileAllocationFixture(t, "../../examples/native_aggregate_replace_test.tj")
	for _, name := range []string{"pickDirect", "pickChain", "pickText", "pickFloat", "pickBool"} {
		f := allocationFunction(t, ir, name)
		if !strings.Contains(f, "%tj.sroa.") || strings.Contains(f, "call ptr @tj_array_fixed(") {
			t.Fatalf("expected replacement: %s\n%s", name, f)
		}
	}
	for _, name := range []string{"retainedArray", "multiUse", "mutate", "throughCall", "nestedEscape", "outOfRange", "dynamicIndex", "publish"} {
		f := allocationFunction(t, ir, name)
		if strings.Contains(f, "%tj.sroa.") || !strings.Contains(f, "call ptr @tj_array_fixed(") {
			t.Fatalf("unexpected replacement: %s\n%s", name, f)
		}
	}
	t.Setenv("TJ_SCALAR_REPLACE", "0")
	t.Setenv("TJ_STACK_BOXES", "0")
	ir = compileAllocationFixture(t, "../../examples/native_aggregate_replace_test.tj")
	if strings.Contains(ir, "%tj.sroa.") || strings.Contains(ir, "call void @tj_scalar_stack_") {
		t.Fatal("disabled options changed IR")
	}
}

func TestMultipleArrayReads(t *testing.T) {
	// Exercise the legacy optimizer independently of the structured pipeline.
	t.Setenv("TJ_STRUCTURED_IR", "0")
	t.Setenv("TJ_DISABLE_NATIVE_TYPES", "0")
	t.Setenv("TJ_DISABLE_NATIVE_OPT", "0")
	t.Setenv("TJ_STACK_BOXES", "1")
	t.Setenv("TJ_SCALAR_REPLACE", "1")
	t.Setenv("TJ_PRECISE_ROOTS", "1")
	t.Setenv("TJ_ROOT_LIVENESS", "1")
	ir := compileAllocationFixture(t, "../../examples/native_multiple_reads_test.tj")
	for _, name := range []string{"two", "repeatIndex", "textPair", "loopPair", "twoArrays", "chainedReads", "chainedText"} {
		f := allocationFunction(t, ir, name)
		want := 2
		if name == "twoArrays" {
			want = 4
		}
		if strings.Count(f, " = getelementptr ptr, ptr ") < want || strings.Count(f, "%tj.sroa.v") < want*2 || strings.Contains(f, "call ptr @tj_array_fixed(") {
			t.Fatalf("expected %d reads replaced: %s\n%s", want, name, f)
		}
	}
	for _, name := range []string{"mutation", "dynamic", "splitBranch", "badIndex", "retainAfter", "aliasEscape", "chainedEscape"} {
		f := allocationFunction(t, ir, name)
		if strings.Contains(f, "%tj.sroa.") || !strings.Contains(f, "call ptr @tj_array_fixed(") {
			t.Fatalf("unexpected replacement: %s\n%s", name, f)
		}
	}
}

// Structured scalar replacement uses SSA values, not the legacy SROA markers.
func TestStructuredPrivateArrayReplacement(t *testing.T) {
	t.Setenv("TJ_STRUCTURED_IR", "1")
	t.Setenv("TJ_DISABLE_NATIVE_TYPES", "0")
	t.Setenv("TJ_DISABLE_NATIVE_OPT", "0")
	t.Setenv("TJ_SCALAR_REPLACE", "1")
	t.Setenv("TJ_PRECISE_ROOTS", "1")
	t.Setenv("TJ_ROOT_LIVENESS", "1")
	for _, fixture := range []struct {
		path  string
		names []string
	}{
		{"../../examples/native_aggregate_replace_test.tj", []string{"pickDirect", "pickChain", "pickFloat", "pickBool", "multiUse"}},
		{"../../examples/native_multiple_reads_test.tj", []string{"two", "repeatIndex", "twoArrays", "chainedReads"}},
	} {
		ir := compileAllocationFixture(t, fixture.path)
		for _, name := range fixture.names {
			f := allocationFunction(t, ir, name)
			for _, forbidden := range []string{"@tj_array_fixed(", "@tj_int(", "@tj_float(", "@tj_bool(", "@tj_index", "%sir.gc.frame"} {
				if strings.Contains(f, forbidden) {
					t.Fatalf("%s retained %s:\n%s", name, forbidden, f)
				}
			}
			if !strings.Contains(f, "ret ") {
				t.Fatalf("missing return: %s", name)
			}
		}
	}
}
