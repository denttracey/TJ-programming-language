package ir

import (
	"strings"
	"testing"
)

func TestTracedSlotVerifier(t *testing.T) {
	for _, kind := range []string{"valid", "uninitialized", "wrong-type", "return", "call", "root", "box", "nonentry", "clear-live", "clear-branch", "clear-cycle", "clear-slot"} {
		t.Run(kind, func(t *testing.T) {
			f := New("traced", []Type{String, Int, Bool}, String)
			f.Emit(0, Void, Root, "", 0)
			b := 0
			if kind == "nonentry" {
				b = f.AddBlock()
				f.Blocks[0].End = Terminator{Kind: "br", Targets: []int{b}}
			}
			slot := f.Emit(b, RootSlotType(String), RootSlot, "")
			if kind != "uninitialized" {
				v := ValueID(0)
				if kind == "wrong-type" {
					v = 1
				}
				f.Emit(b, Void, RootStore, "", slot, v)
			}
			if kind == "clear-live" {
				f.Emit(b, Void, RootClear, "", 0)
				f.Emit(b, Void, RootStore, "", slot, 0)
			} else if kind == "clear-slot" {
				f.Emit(b, Void, RootClear, "", slot)
			} else {
				f.Emit(b, Void, RootClear, "", 0)
			}
			if kind == "clear-branch" {
				next := f.AddBlock()
				f.Blocks[b].End = Terminator{Kind: "br", Targets: []int{next}}
				b = next
				f.Emit(b, Void, RootStore, "", slot, 0)
			}
			if kind == "clear-cycle" {
				loop := f.AddBlock()
				end := f.AddBlock()
				f.Blocks[b].End = Terminator{Kind: "br", Targets: []int{loop}}
				f.Emit(loop, Void, Poll, "")
				f.Emit(loop, Void, RootClear, "", 0)
				f.Blocks[loop].End = Terminator{Kind: "cond", Value: 2, Targets: []int{loop, end}}
				b = end
			}
			v := f.Emit(b, String, RootLoad, "", slot)
			f.Emit(b, Void, Root, "", v)
			switch kind {
			case "return":
				v = slot
			case "root":
				f.Emit(b, Void, Root, "", slot)
			case "box":
				f.Emit(b, BoxType(Int), Box, "", slot)
			case "call":
				f.Signatures = map[string]Signature{"leak": NewSignature([]Type{RootSlotType(String)}, String)}
				v = f.Emit(b, String, Call, "leak", slot)
				f.Emit(b, Void, Root, "", v)
			}
			f.Blocks[b].End = Terminator{Kind: "ret", Value: v}
			_, err := f.Verify()
			if (err == nil) != (kind == "valid") {
				t.Fatalf("verify %s: %v", kind, err)
			}
			if kind == "valid" {
				ll, e := f.LowerExecutableBody()
				if e != nil || !strings.Contains(ll, "store ptr null, ptr %sir.root.0") || !strings.Contains(ll, "load ptr") {
					t.Fatalf("lower %v %s", e, ll)
				}
			}
		})
	}
}

func TestPrivateCFGMixedMaterialization(t *testing.T) {
	typ := ObjectType("Mixed")
	f := New("mixed", []Type{String, Int, Bool}, Int)
	f.Objects = map[Type]ObjectSchema{typ: {Fields: []ObjectField{{"child", String}, {"x", Int}}, Constructible: true}}
	f.Signatures = map[string]Signature{"use": NewSignature([]Type{typ}, Int)}
	f.Emit(0, Void, Root, "", 0)
	box := f.Emit(0, BoxType(Int), Box, "", 1)
	f.Emit(0, Void, Root, "", box)
	obj := f.Emit(0, typ, ObjectNew, "", 0, box)
	f.Emit(0, Void, Root, "", obj)
	a, b := f.AddBlock(), f.AddBlock()
	f.Blocks[0].End = Terminator{Kind: "cond", Value: 2, Targets: []int{a, b}}
	x := f.Emit(a, Int, Call, "use", obj)
	f.Blocks[a].End = Terminator{Kind: "ret", Value: x}
	y := f.Emit(b, Int, FieldRead, "x", obj)
	f.Blocks[b].End = Terminator{Kind: "ret", Value: y}
	before, e := f.LowerExecutableBody()
	if e != nil {
		t.Fatal(e)
	}
	out := f.PromotePrivateFields().ShortenRoots()
	if out == f {
		t.Fatal("missed promotion")
	}
	ll, e := out.LowerExecutableBody()
	if e != nil {
		t.Fatal(e)
	}
	if strings.Count(ll, "@tj_struct_fixed(") != 1 || strings.Contains(strings.Split(ll, "sir.b1:")[0], "@tj_struct_fixed(") || !strings.Contains(ll, "load ptr") || !strings.Contains(ll, "store ptr null") {
		t.Fatal(ll)
	}
	after, e := f.LowerExecutableBody()
	if e != nil || before != after {
		t.Fatal("input modified")
	}
}
