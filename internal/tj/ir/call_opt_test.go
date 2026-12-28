package ir

import (
	"reflect"
	"strings"
	"testing"
)

func verifyCallTest(t *testing.T, f *Function) {
	t.Helper()
	if _, err := f.Verify(); err != nil {
		t.Fatal(err)
	}
}

func TestCallOptimizationTransitiveAndImmutable(t *testing.T) {
	sigs := map[string]Signature{"leaf": NewSignature([]Type{Int, Int}, Int), "middle": NewSignature(nil, Int), "cycleA": NewSignature([]Type{Int}, Int), "cycleB": NewSignature([]Type{Int}, Int)}
	leaf := New("leaf", []Type{Int, Int}, Int)
	leaf.Signatures = sigs
	x := leaf.Emit(0, Int, Mul, "", 0, 1)
	leaf.Blocks[0].End = Terminator{Kind: "ret", Value: x}
	middle := New("middle", nil, Int)
	middle.Signatures = sigs
	a := middle.Emit(0, Int, Const, "6")
	b := middle.Emit(0, Int, Const, "7")
	r := middle.Emit(0, Int, Call, "leaf", a, b)
	middle.Blocks[0].End = Terminator{Kind: "ret", Value: r}
	caller := New("caller", []Type{Int}, Int)
	caller.Signatures = sigs
	r = caller.Emit(0, Int, Call, "middle")
	r = caller.Emit(0, Int, Call, "leaf", 0, r)
	caller.Blocks[0].End = Terminator{Kind: "ret", Value: r}
	cycA := New("cycleA", []Type{Int}, Int)
	cycA.Signatures = sigs
	r = cycA.Emit(0, Int, Call, "cycleB", 0)
	cycA.Blocks[0].End = Terminator{Kind: "ret", Value: r}
	cycB := New("cycleB", []Type{Int}, Int)
	cycB.Signatures = sigs
	r = cycB.Emit(0, Int, Call, "cycleA", 0)
	cycB.Blocks[0].End = Terminator{Kind: "ret", Value: r}
	for _, f := range []*Function{leaf, middle, caller, cycA, cycB} {
		verifyCallTest(t, f)
	}
	before, _ := caller.LowerBody()
	opt := CallOptions{true, true, true}
	ts := ExtendCallTemplates([]*Function{middle, cycA, leaf, cycB}, opt)
	if len(ts) != 2 || ts["middle"] == nil {
		t.Fatalf("unexpected template set: %v", ts)
	}
	out := caller.OptimizeCalls(ts, opt)
	verifyCallTest(t, out)
	body, _ := out.LowerBody()
	if strings.Contains(body, "@tj_fn_") || !strings.Contains(body, "mul i64 %arg0, 42") || strings.Count(body, "call void @tj_gc_poll()") != 3 {
		t.Fatal(body)
	}
	after, _ := caller.LowerBody()
	if before != after {
		t.Fatal("input graph modified")
	}
	if caller.OptimizeCalls(ts, CallOptions{}) != caller {
		t.Fatal("disabled pass changed graph")
	}
}

func TestCallOptimizationPhiAndBudget(t *testing.T) {
	id := New("id", []Type{Bool}, Bool)
	id.Blocks[0].End = Terminator{Kind: "ret", Value: 0}
	f := New("phi", []Type{Bool, Bool}, Bool)
	f.Signatures = map[string]Signature{"id": NewSignature([]Type{Bool}, Bool)}
	left, right, join := f.AddBlock(), f.AddBlock(), f.AddBlock()
	f.Blocks[0].End = Terminator{"cond", 0, []int{left, right}}
	a := f.Emit(left, Bool, Call, "id", 0)
	b := f.Emit(right, Bool, Call, "id", 1)
	f.Blocks[left].End = Terminator{Kind: "br", Targets: []int{join}}
	f.Blocks[right].End = Terminator{Kind: "br", Targets: []int{join}}
	p := f.EmitPhi(join, Bool, []ValueID{a, b}, []int{left, right})
	f.Blocks[join].End = Terminator{Kind: "ret", Value: p}
	verifyCallTest(t, f)
	out := f.OptimizeCalls(map[string]*Function{"id": id}, CallOptions{Inline: true})
	verifyCallTest(t, out)
	if !reflect.DeepEqual(out.Blocks[join].Instructions[0].Args, []ValueID{0, 1}) {
		t.Fatal(out.Blocks[join])
	}
	limit := New("limit", []Type{Bool}, Bool)
	limit.Signatures = f.Signatures
	var result ValueID = 0
	for n := 0; n < 55; n++ {
		result = limit.Emit(0, Bool, Call, "id", result)
	}
	limit.Blocks[0].End = Terminator{Kind: "ret", Value: result}
	out = limit.OptimizeCalls(map[string]*Function{"id": id}, CallOptions{Inline: true})
	verifyCallTest(t, out)
	calls, polls := 0, 0
	for _, in := range out.Blocks[0].Instructions {
		if in.Op == Call {
			calls++
		}
		if in.Op == Poll {
			polls++
		}
	}
	if calls != 7 || polls != 48 {
		t.Fatalf("calls=%d polls=%d", calls, polls)
	}
}
