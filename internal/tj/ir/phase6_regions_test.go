package ir

import (
	"strings"
	"testing"
)

func TestRootSlotSingleEntryChain(t *testing.T) {
	f := New("chain", nil, String)
	first := f.Emit(0, String, StringNew, "a")
	f.Emit(0, Void, Root, "", first)
	b := f.AddBlock()
	f.Blocks[0].End = Terminator{Kind: "br", Targets: []int{b}}
	f.Emit(b, Void, RootClear, "", first)
	second := f.Emit(b, String, StringNew, "b")
	f.Emit(b, Void, Root, "", second)
	f.Emit(b, Void, RootClear, "", second)
	// Return a separate rooted value; returned roots cannot be cleared.
	third := f.Emit(b, String, StringNew, "c")
	f.Emit(b, Void, Root, "", third)
	f.Blocks[b].End = Terminator{Kind: "ret", Value: third}
	body, err := f.LowerExecutableBody()
	if err != nil || !strings.Contains(body, "%sir.gc.roots = alloca [2 x ptr]") {
		t.Fatalf("%v\n%s", err, body)
	}
}

func TestIdenticalEdgesAcrossCFG(t *testing.T) {
	typ := ObjectType("Cell")
	f := New("edges", []Type{String, String, Bool}, typ)
	f.Objects = map[Type]ObjectSchema{typ: {Fields: []ObjectField{{"child", String}}, Constructible: true}}
	f.Emit(0, Void, Root, "", 0)
	f.Emit(0, Void, Root, "", 1)
	obj := f.Emit(0, typ, ObjectNew, "", 0)
	f.Emit(0, Void, Root, "", obj)
	a, b := f.AddBlock(), f.AddBlock()
	f.Blocks[0].End = Terminator{Kind: "cond", Value: 2, Targets: []int{a, b}}
	w := f.Emit(a, Void, FieldWrite, "child", obj, 0)
	f.Blocks[a].End = Terminator{Kind: "ret", Value: obj}
	f.Emit(b, Void, FieldWrite, "child", obj, 0)
	f.Blocks[b].End = Terminator{Kind: "ret", Value: obj}
	body, err := f.LowerExecutableBody()
	if err != nil || strings.Count(body, "TJ static identical private edge") != 2 {
		t.Fatalf("%v\n%s", err, body)
	}
	f.Blocks[a].Instructions[0].Args[1] = 1
	body, err = f.LowerExecutableBody()
	if err != nil || f.privateIdenticalEdges()[w] || strings.Contains(body, "TJ static identical private edge") {
		t.Fatalf("%v\n%s", err, body)
	}
}

func TestRootCFGInterferenceAcrossJoin(t *testing.T) {
	for _, missingClear := range []bool{false, true} {
		f := New("diamond", []Type{Bool}, Int)
		first := f.Emit(0, String, StringNew, "first")
		f.Emit(0, Void, Root, "", first)
		a, b, j := f.AddBlock(), f.AddBlock(), f.AddBlock()
		f.Blocks[0].End = Terminator{Kind: "cond", Value: 0, Targets: []int{a, b}}
		f.Emit(a, Void, RootClear, "", first)
		if !missingClear {
			f.Emit(b, Void, RootClear, "", first)
		}
		f.Blocks[a].End = Terminator{Kind: "br", Targets: []int{j}}
		f.Blocks[b].End = Terminator{Kind: "br", Targets: []int{j}}
		second := f.Emit(j, String, StringNew, "second")
		f.Emit(j, Void, Root, "", second)
		f.Emit(j, Void, RootClear, "", second)
		result := f.Emit(j, Int, Const, "1")
		f.Blocks[j].End = Terminator{Kind: "ret", Value: result}
		if _, err := f.Verify(); err != nil {
			t.Fatal(err)
		}
		slots, count := f.rootSlotLayout(2)
		want := 1
		if missingClear {
			want = 2
		}
		if count != want || (slots[0] == slots[1]) == missingClear {
			t.Fatalf("missingClear=%v slots=%v count=%d", missingClear, slots, count)
		}
	}
}
