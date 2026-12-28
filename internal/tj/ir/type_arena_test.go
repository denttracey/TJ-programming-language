package ir

import "testing"

func TestStructuralTypeArena(t *testing.T) {
	a := newTypeArena()
	inner := ArrayType(Int)
	m := TypedMap(String, inner)
	id := a.intern(m)
	if id == 0 || a.intern(m) != id || a.nodes[id].key != a.intern(String) || a.nodes[id].elem != a.intern(inner) || a.nodes[a.intern(inner)].elem != a.intern(Int) {
		t.Fatal("noncanonical children")
	}
	if a.intern(TypedMap(Int, inner)) == id || a.intern(RootSlotType(inner)) == a.intern(inner) {
		t.Fatal("type collision")
	}
	f := New("invalid", nil, Void)
	f.Next = 1 << 30
	f.Blocks[0].End = Terminator{Kind: "ret", Value: -1}
	if _, err := f.Verify(); err == nil {
		t.Fatal("oversized definition range accepted")
	}
}

func TestMutableInstructionNumericArena(t *testing.T) {
	f := New("numeric", []Type{Int}, Int)
	a := f.Emit(0, ArrayType(Int), ArrayNew, "", 0)
	b := f.Emit(0, ArrayType(Int), ArrayNew, "", 0)
	x, y := f.Blocks[0].Instructions[0], f.Blocks[0].Instructions[1]
	if x.typeRef.arena != f.types || y.typeRef.arena != f.types || x.typeRef.id != y.typeRef.id || x.Type() != ArrayType(Int) {
		t.Fatal("types are not shared numeric references")
	}
	if cap(x.Args) != len(x.Args) || cap(y.Args) != len(y.Args) {
		t.Fatal("operand spans can overwrite a following span")
	}
	expanded := append(x.Args, b)
	expanded[0] = a
	if x.Args[0] != 0 || y.Args[0] != 0 {
		t.Fatal("copy-on-append corrupted neighboring operand")
	}
}

func TestSignatureArenaDirectReservation(t *testing.T) {
	var a SignatureArena
	first := a.New([]Type{Int, ArrayType(String)}, Bool)
	for i := 0; i < 4096; i++ {
		a.New([]Type{Bool, Float, Int}, Int)
	}
	if first.ParamCount() != 2 || first.Param(0) != Int || first.Param(1) != ArrayType(String) || first.Result() != Bool {
		t.Fatal("signature overwritten by later reservations")
	}
	if cap(first.paramIDs) != len(first.paramIDs) {
		t.Fatal("signature can overwrite adjacent span")
	}
	shared := a.New([]Type{Int, ArrayType(String)}, Int)
	if &shared.paramIDs[0] != &first.paramIDs[0] || shared.Result() != Int {
		t.Fatal("equal shapes not shared or result corrupted")
	}
	different := a.New([]Type{Int, ArrayType(Int)}, Int)
	if &different.paramIDs[0] == &first.paramIDs[0] {
		t.Fatal("different shapes aliased")
	}
	second := first
	if second.Param(1) != first.Param(1) || second.Result() != first.Result() {
		t.Fatal("signature sharing changed ABI")
	}
}

func TestSharedSignatureVerifierWorkspace(t *testing.T) {
	sig := NewSignature([]Type{Int}, Int)
	for i := 0; i < 32; i++ {
		f := NewWithSignature("shared", sig)
		if f.Signature.types != sig.types || &f.Signature.paramIDs[0] != &sig.paramIDs[0] {
			t.Fatal("signature copied")
		}
		v := f.Emit(0, Int, Add, "", 0, 0)
		f.Blocks[0].End = Terminator{Kind: "ret", Value: v}
		if err := f.VerifyFast(); err != nil {
			t.Fatal(err)
		}
		f.Blocks[0].Instructions[0].ID = 0
		if err := f.VerifyFast(); err == nil {
			t.Fatal("duplicate definition accepted")
		}
	}
}

func TestSignatureArenaLargeAndEmptyShapes(t *testing.T) {
	var arena SignatureArena
	empty := arena.New(nil, Bool)
	params := make([]Type, 40)
	for i := range params {
		params[i] = Int
	}
	first := arena.New(params, Float)
	second := arena.New(params, Bool)
	if empty.ParamCount() != 0 || empty.Result() != Bool ||
		first.ParamCount() != len(params) || first.Param(39) != Int ||
		first.Result() != Float || second.Result() != Bool ||
		&first.paramIDs[0] != &second.paramIDs[0] {
		t.Fatal("large or empty signature span mismatch")
	}
}
