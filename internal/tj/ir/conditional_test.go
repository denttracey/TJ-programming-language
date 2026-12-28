package ir

import (
	"strings"
	"testing"
)

func TestConditionalConstantsPhiAndDeadEffect(t *testing.T) {
	f := New("conditional", []Type{Bool, Int}, Int)
	f.Signatures = map[string]Signature{"effect": NewSignature([]Type{Int}, Int)}
	l, r, j, d, ok := f.AddBlock(), f.AddBlock(), f.AddBlock(), f.AddBlock(), f.AddBlock()
	f.Blocks[0].End = Terminator{"cond", 0, []int{l, r}}
	a := f.Emit(l, Bool, Const, "1")
	b := f.Emit(r, Bool, Const, "1")
	f.Blocks[l].End = Terminator{Kind: "br", Targets: []int{j}}
	f.Blocks[r].End = Terminator{Kind: "br", Targets: []int{j}}
	p := f.EmitPhi(j, Bool, []ValueID{a, b}, []int{l, r})
	f.Blocks[j].End = Terminator{"cond", p, []int{ok, d}}
	x := f.Emit(d, Int, Call, "effect", 1)
	f.Blocks[d].End = Terminator{Kind: "ret", Value: x}
	f.Blocks[ok].End = Terminator{Kind: "ret", Value: 1}
	verifyCallTest(t, f)
	before, _ := f.LowerBody()
	out := f.ConditionalConstants()
	verifyCallTest(t, out)
	after, _ := out.LowerBody()
	if len(out.Blocks) != 5 || strings.Contains(after, "@tj_fn_effect") || !strings.Contains(before, "@tj_fn_effect") {
		t.Fatalf("before:\n%s\nafter:\n%s", before, after)
	}
	if orig, _ := f.LowerBody(); orig != before {
		t.Fatal("input modified")
	}
}

func TestConditionalConstantsLoopBackedgeBecomesOverdefined(t *testing.T) {
	f := New("loop", nil, Int)
	head, body, exit := f.AddBlock(), f.AddBlock(), f.AddBlock()
	zero := f.Emit(0, Int, Const, "0")
	one := f.Emit(0, Int, Const, "1")
	f.Blocks[0].End = Terminator{Kind: "br", Targets: []int{head}}
	p := f.EmitPhi(head, Int, []ValueID{zero, 0}, []int{0, body})
	c := f.Emit(head, Bool, Eq, "", p, zero)
	f.Blocks[head].End = Terminator{"cond", c, []int{body, exit}}
	next := f.Emit(body, Int, Add, "", p, one)
	f.Emit(body, Void, Poll, "")
	f.Blocks[body].End = Terminator{Kind: "br", Targets: []int{head}}
	f.Blocks[head].Instructions[0].Args[1] = next
	f.Blocks[exit].End = Terminator{Kind: "ret", Value: p}
	verifyCallTest(t, f)
	out := f.ConditionalConstants()
	if out != f {
		t.Fatal("loop backedge must invalidate initial constant")
	}
}

func TestCFGSpecializationCacheAndInline(t *testing.T) {
	sigs := map[string]Signature{"choose": NewSignature([]Type{Int, Bool}, Int)}
	callee := New("choose", []Type{Int, Bool}, Int)
	callee.Signatures = sigs
	l, r := callee.AddBlock(), callee.AddBlock()
	callee.Blocks[0].End = Terminator{"cond", 1, []int{l, r}}
	callee.Blocks[l].End = Terminator{Kind: "ret", Value: 0}
	x := callee.Emit(r, Int, Const, "7")
	callee.Blocks[r].End = Terminator{Kind: "ret", Value: x}
	verifyCallTest(t, callee)
	f := New("caller", []Type{Int, Bool}, Int)
	f.Signatures = sigs
	c := f.Emit(0, Bool, Const, "1")
	a := f.Emit(0, Int, Call, "choose", 0, c)
	b := f.Emit(0, Int, Call, "choose", a, c)
	d := f.Emit(0, Int, Call, "choose", b, 1)
	f.Blocks[0].End = Terminator{Kind: "ret", Value: d}
	verifyCallTest(t, f)
	p := NewClonePlan([]*Function{callee}, sigs)
	p.Reserved["__tj_spec_0"] = true
	rewritten := p.Rewrite(f)
	verifyCallTest(t, rewritten)
	if len(p.Clones) != 1 || p.Clones[0].Name != "__tj_spec_1" || len(p.Clones[0].Blocks) != 2 {
		t.Fatal(p.Clones)
	}
	p.Rewrite(f)
	if len(p.Clones) != 1 {
		t.Fatal("duplicate clone")
	}
	out := p.InlineCFG(rewritten, false)
	verifyCallTest(t, out)
	s, _ := out.LowerBody()
	if strings.Contains(s, "@tj_fn_choose(") || !strings.Contains(s, "phi i64") || !strings.Contains(s, "@tj_gc_poll(") {
		t.Fatal(s)
	}
	old, _ := f.LowerBody()
	if strings.Contains(old, "@tj_fn___tj_spec_") {
		t.Fatal("caller mutated")
	}
}
