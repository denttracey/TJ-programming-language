package qualification

import (
	"testing"
	"tjlang/internal/tj/ir"
)

func TestPruneUnreachablePhi(t *testing.T) {
	f := ir.New("dead_post", []ir.Type{ir.Int}, ir.Int)
	dead := f.AddBlock()
	join := f.AddBlock()
	f.Blocks[0].End = ir.Terminator{Kind: "br", Targets: []int{join}}
	v := f.Emit(dead, ir.Int, ir.Const, "42")
	f.Blocks[dead].End = ir.Terminator{Kind: "br", Targets: []int{join}}
	phi := f.EmitPhi(join, ir.Int, []ir.ValueID{0, v}, []int{0, dead})
	f.Blocks[join].End = ir.Terminator{Kind: "ret", Value: phi}
	if _, err := f.Verify(); err == nil {
		t.Fatal("verifier accepted unreachable block")
	}
	if !f.PruneUnreachable() {
		t.Fatal("valid unreachable pruning rejected")
	}
	if _, err := f.Verify(); err != nil {
		t.Fatal(err)
	}
	if len(f.Blocks) != 2 || f.Next != 2 || len(f.Blocks[1].Instructions[0].Incoming) != 1 || f.Blocks[1].End.Value != 1 {
		t.Fatal("incorrect dense SSA or phi remap")
	}
}

func TestPruneUnreachableRejectsLiveUse(t *testing.T) {
	f := ir.New("bad_dead_use", []ir.Type{ir.Int}, ir.Int)
	dead := f.AddBlock()
	v := f.Emit(dead, ir.Int, ir.Const, "42")
	f.Blocks[dead].End = ir.Terminator{Kind: "ret", Value: v}
	f.Blocks[0].End = ir.Terminator{Kind: "ret", Value: v}
	if f.PruneUnreachable() {
		t.Fatal("accepted live use of dead definition")
	}
	if len(f.Blocks) != 2 {
		t.Fatal("failed pruning mutated original graph")
	}
}
