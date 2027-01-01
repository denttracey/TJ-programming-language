package ir

import (
	"strings"
	"testing"
)

func TestDeadBranchRoot(t *testing.T) {
	for _, kind := range []string{"dead", "join-live", "multiple-predecessors", "borrowed"} {
		t.Run(kind, func(t *testing.T) {
			f := New("branchRoot", []Type{Bool, String}, Int)
			f.Signatures = map[string]Signature{"consume": NewSignature([]Type{String}, Int)}
			f.Emit(0, Void, Root, "", 1)
			n := f.Emit(0, Int, Const, "1")
			v := ValueID(1)
			if kind != "borrowed" {
				v = f.Emit(0, String, StringNew, "fresh")
				f.Emit(0, Void, Root, "", v)
			}
			live, dead, end := f.AddBlock(), f.AddBlock(), f.AddBlock()
			f.Blocks[0].End = Terminator{Kind: "cond", Value: 0, Targets: []int{live, dead}}
			f.Emit(live, Int, Call, "consume", v)
			target := end
			if kind == "multiple-predecessors" {
				target = dead
			}
			f.Blocks[live].End = Terminator{Kind: "br", Targets: []int{target}}
			f.Emit(dead, Void, Poll, "")
			f.Blocks[dead].End = Terminator{Kind: "br", Targets: []int{end}}
			if kind == "join-live" {
				f.Emit(end, Int, Call, "consume", v)
			}
			f.Blocks[end].End = Terminator{Kind: "ret", Value: n}
			if e := f.VerifyFast(); e != nil {
				t.Fatal(e)
			}
			for _, mode := range []string{"", "0", "1"} {
				t.Setenv("TJ_COMPILER_CROSS_BLOCK_LIFETIME", mode)
				out := f.ShortenRoots()
				ins := out.Blocks[dead].Instructions[0]
				found := ins.Op == RootClear && ins.Args[0] == v
				if found != (kind == "dead" && mode != "0") {
					t.Fatalf("%s/%q: incorrect dead-arm clear", kind, mode)
				}
				if _, e := out.LowerExecutableBody(); e != nil {
					t.Fatal(e)
				}
			}
		})
	}
}

func TestUnusedManagedFieldInExtendedGraph(t *testing.T) {
	for _, kind := range []string{"unused", "read", "write", "escape"} {
		t.Run(kind, func(t *testing.T) {
			typ := ObjectType("Mixed")
			f := New("mixed", []Type{String, Int}, Int)
			f.Objects = map[Type]ObjectSchema{typ: {Fields: []ObjectField{{"data", String}, {"n", Int}}, Constructible: true}}
			f.Signatures = map[string]Signature{"consume": NewSignature([]Type{typ}, Int)}
			f.Emit(0, Void, Root, "", 0)
			obj := f.Emit(0, typ, ScalarObjectNew, "", 0, 1)
			f.Emit(0, Void, Root, "", obj)
			// A checked runtime operation makes this an extended graph.
			lv := f.Emit(0, BoxType(Int), RuntimeCall, "len", 0)
			f.Emit(0, Void, Root, "", lv)
			switch kind {
			case "read":
				v := f.Emit(0, String, FieldRead, "data", obj)
				f.Emit(0, Void, Root, "", v)
			case "write":
				f.Emit(0, Void, FieldWrite, "data", obj, 0)
			case "escape":
				f.Emit(0, Int, Call, "consume", obj)
			}
			n := f.Emit(0, Int, FieldRead, "n", obj)
			f.Blocks[0].End = Terminator{Kind: "ret", Value: n}
			if e := f.VerifyFast(); e != nil {
				t.Fatal(e)
			}
			out := f.PromotePrivateFields()
			ll, e := out.LowerExecutableBody()
			if e != nil {
				t.Fatal(e)
			}
			if strings.Contains(ll, "call ptr @tj_struct_direct(") != (kind != "unused") {
				t.Fatal(ll)
			}
			if kind == "unused" {
				for _, ins := range out.Blocks[0].Instructions {
					if ins.Op == RootSlot {
						t.Fatal("unused reference retained in addressable root slot")
					}
				}
			}
		})
	}
}
