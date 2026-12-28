package ir

import "testing"

func TestTypedBorrowFacts(t *testing.T) {
	a := ArrayType(Int)
	f := New("reader", []Type{a, Int}, Int)
	f.Emit(0, Void, Root, "", 0)
	box := f.Emit(0, BoxType(Int), Box, "", 1)
	f.Emit(0, Void, Root, "", box)
	v := f.Emit(0, Int, ArrayRead, "", 0, box)
	f.Blocks[0].End = Terminator{Kind: "ret", Value: v}
	if _, err := f.Verify(); err != nil {
		t.Fatal(err)
	}
	if !f.BorrowFacts()[0].Safe || f.BorrowFacts()[1].Safe {
		t.Fatal("incorrect scalar read fact")
	}
	g := New("forward", []Type{a, Int}, Int)
	g.Signatures = map[string]Signature{"reader": NewSignature([]Type{a, Int}, Int)}
	g.Emit(0, Void, Root, "", 0)
	v = g.Emit(0, Int, Call, "reader", 0, 1)
	g.Blocks[0].End = Terminator{Kind: "ret", Value: v}
	if _, err := g.Verify(); err != nil {
		t.Fatal(err)
	}
	fact := g.BorrowFacts()[0]
	if !fact.Safe || len(fact.Dependencies) != 1 || fact.Dependencies[0] != (BorrowDependency{"tj_fn_reader", 0}) {
		t.Fatalf("%+v", fact)
	}
	h := New("retain", []Type{a}, a)
	h.Emit(0, Void, Root, "", 0)
	h.Blocks[0].End = Terminator{Kind: "ret", Value: 0}
	if _, err := h.Verify(); err != nil {
		t.Fatal(err)
	}
	if h.BorrowFacts()[0].Safe {
		t.Fatal("return was classified as noncapture")
	}
}

func TestTransparentBorrowAliases(t *testing.T) {
	for _, kind := range []string{"widen-read", "widen-return", "slot-read", "slot-return", "multi-store"} {
		t.Run(kind, func(t *testing.T) {
			result := Int
			if kind == "widen-return" || kind == "slot-return" {
				result = Any
			}
			f := New("alias", []Type{String}, result)
			f.Emit(0, Void, Root, "", 0)
			v := f.Emit(0, Any, Widen, "", 0)
			f.Emit(0, Void, Root, "", v)
			if kind == "slot-read" || kind == "slot-return" || kind == "multi-store" {
				slot := f.Emit(0, RootSlotType(Any), RootSlot, "")
				f.Emit(0, Void, RootStore, "", slot, v)
				if kind == "multi-store" {
					f.Emit(0, Void, RootStore, "", slot, v)
				}
				v = f.Emit(0, Any, RootLoad, "", slot)
				f.Emit(0, Void, Root, "", v)
			}
			if result == Int {
				v = f.Emit(0, BoxType(Int), RuntimeCall, "len", v)
				f.Emit(0, Void, Root, "", v)
				v = f.Emit(0, Int, Unbox, "", v)
			}
			f.Blocks[0].End = Terminator{Kind: "ret", Value: v}
			if _, err := f.Verify(); err != nil {
				t.Fatal(err)
			}
			want := kind == "widen-read" || kind == "slot-read" || kind == "multi-store"
			if f.BorrowFacts()[0].Safe != want {
				t.Fatalf("unexpected fact: %+v", f.BorrowFacts()[0])
			}
		})
	}
}

func TestBorrowSlotJoins(t *testing.T) {
	for _, conflict := range []bool{false, true} {
		for _, capture := range []bool{false, true} {
			result := Int
			if capture {
				result = String
			}
			f := New("slot_join", []Type{String, String}, result)
			f.Emit(0, Void, Root, "", 0)
			f.Emit(0, Void, Root, "", 1)
			slot := f.Emit(0, RootSlotType(String), RootSlot, "")
			f.Emit(0, Void, RootStore, "", slot, 0)
			second := ValueID(0)
			if conflict {
				second = 1
			}
			f.Emit(0, Void, RootStore, "", slot, second)
			v := f.Emit(0, String, RootLoad, "", slot)
			f.Emit(0, Void, Root, "", v)
			if !capture {
				v = f.Emit(0, BoxType(Int), RuntimeCall, "len", v)
				f.Emit(0, Void, Root, "", v)
				v = f.Emit(0, Int, Unbox, "", v)
			}
			f.Blocks[0].End = Terminator{Kind: "ret", Value: v}
			if _, e := f.Verify(); e != nil {
				t.Fatal(e)
			}
			facts := f.BorrowFacts()
			if facts[0].Safe != (!capture) || facts[1].Safe != (!conflict || !capture) {
				t.Fatalf("conflict=%v capture=%v facts=%+v", conflict, capture, facts)
			}
		}
	}
}

func TestResolveBorrowFacts(t *testing.T) {
	dep := func(name string) BorrowDependency { return BorrowDependency{name, 0} }
	facts := map[string][]BorrowFact{
		"a": {{true, []BorrowDependency{dep("b")}}},
		"b": {{true, []BorrowDependency{dep("a")}}},
		"c": {{true, []BorrowDependency{dep("missing")}}},
		"d": {{true, []BorrowDependency{dep("c")}}},
		"e": {{false, nil}},
		"f": {{true, []BorrowDependency{dep("e")}}},
		"g": {{true, []BorrowDependency{{"a", 1}}}},
	}
	got := ResolveBorrowFacts(facts)
	for name := range facts {
		if got[dep(name)] != (name == "a" || name == "b") {
			t.Fatalf("%s: %v", name, got)
		}
	}
}

func TestRepeatedBorrowArguments(t *testing.T) {
	f := New("repeat", []Type{String}, Int)
	f.Signatures = map[string]Signature{"reader": NewSignature([]Type{String, String}, Int)}
	f.Emit(0, Void, Root, "", 0)
	v := f.Emit(0, Int, Call, "reader", 0, 0)
	f.Blocks[0].End = Terminator{Kind: "ret", Value: v}
	if _, e := f.Verify(); e != nil {
		t.Fatal(e)
	}
	fact := f.BorrowFacts()[0]
	if !fact.Safe || len(fact.Dependencies) != 2 {
		t.Fatalf("%+v", fact)
	}
	for _, safe := range []bool{true, false} {
		resolved := ResolveBorrowFacts(map[string][]BorrowFact{"repeat": {fact}, "tj_fn_reader": {{Safe: true}, {Safe: safe}}})
		if resolved[BorrowDependency{"repeat", 0}] != safe {
			t.Fatal("second argument capture did not propagate")
		}
	}
}

func TestDerivedManagedBorrow(t *testing.T) {
	for _, escape := range []bool{false, true} {
		result := Int
		if escape {
			result = String
		}
		f := New("derived", []Type{ArrayType(String), Int}, result)
		f.Emit(0, Void, Root, "", 0)
		index := f.Emit(0, BoxType(Int), Box, "", 1)
		f.Emit(0, Void, Root, "", index)
		v := f.Emit(0, String, ArrayRead, "", 0, index)
		f.Emit(0, Void, Root, "", v)
		if !escape {
			v = f.Emit(0, BoxType(Int), RuntimeCall, "len", v)
			f.Emit(0, Void, Root, "", v)
			v = f.Emit(0, Int, Unbox, "", v)
		}
		f.Blocks[0].End = Terminator{Kind: "ret", Value: v}
		if _, err := f.Verify(); err != nil {
			t.Fatal(err)
		}
		if f.BorrowFacts()[0].Safe == escape {
			t.Fatalf("escape=%v facts=%+v", escape, f.BorrowFacts())
		}
	}
}
