package ir

import "testing"

func TestCoalescePollCycles(t *testing.T) {
	f := New("loop", []Type{Int}, Int)
	h := f.AddBlock()
	a := f.AddBlock()
	b := f.AddBlock()
	exit := f.AddBlock()
	f.Blocks[0].End = Terminator{Kind: "br", Targets: []int{h}}
	f.Emit(h, Void, Poll, "loop")
	f.Blocks[h].End = Terminator{Kind: "cond", Targets: []int{a, exit}}
	f.Emit(a, Int, Call, "callee", 0)
	f.Blocks[a].End = Terminator{Kind: "br", Targets: []int{h}}
	f.Blocks[b].End = Terminator{Kind: "br", Targets: []int{exit}}
	f.Blocks[exit].End = Terminator{Kind: "ret", Value: 0}
	if !f.pollCycles(true) {
		t.Fatal("guaranteed scalar-call poll should cover cycle")
	}
	f.Blocks[h].End = Terminator{Kind: "cond", Targets: []int{a, b}}
	f.Blocks[b].End = Terminator{Kind: "br", Targets: []int{h}}
	if f.pollCycles(true) {
		t.Fatal("alternate backedge bypasses scalar call")
	}
	f.Emit(b, Void, Poll, "")
	if !f.pollCycles(true) {
		t.Fatal("explicit poll covers alternate backedge")
	}
	if !f.pollCycles(false) {
		t.Fatal("reference poll coverage lost")
	}
}
