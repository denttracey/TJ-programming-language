package ir

import (
	"strings"
	"testing"
)

func TestCrossBlockLifetime(t *testing.T) {
	for _, kind := range []string{"fresh", "bypass", "live-successor"} {
		t.Run(kind, func(t *testing.T) {
			f := New("crossLoop", []Type{Bool}, Int)
			f.Signatures = map[string]Signature{"consume": NewSignature([]Type{String}, Int)}
			n := f.Emit(0, Int, Const, "1")
			def, use, tail, end := f.AddBlock(), f.AddBlock(), f.AddBlock(), f.AddBlock()
			f.Blocks[0].End = Terminator{Kind: "br", Targets: []int{def}}
			v := f.Emit(def, String, StringNew, "fresh")
			f.Emit(def, Void, Root, "", v)
			f.Blocks[def].End = Terminator{Kind: "br", Targets: []int{use}}
			f.Emit(use, Int, Call, "consume", v)
			at := len(f.Blocks[use].Instructions) - 1
			f.Blocks[use].End = Terminator{Kind: "br", Targets: []int{tail}}
			if kind == "live-successor" {
				f.Emit(tail, Int, Call, "consume", v)
			}
			f.Emit(tail, Void, Poll, "")
			target := def
			if kind == "bypass" {
				target = use
			}
			f.Blocks[tail].End = Terminator{Kind: "cond", Value: 0, Targets: []int{target, end}}
			f.Blocks[end].End = Terminator{Kind: "ret", Value: n}
			if _, e := f.Verify(); e != nil {
				t.Fatal(e)
			}
			if f.rootCanClear(v, use, at) != (kind == "fresh") {
				t.Fatal("incorrect proof")
			}
			for _, mode := range []string{"0", "", "1"} {
				t.Setenv("TJ_COMPILER_CROSS_BLOCK_LIFETIME", mode)
				out := f.ShortenRoots()
				if _, e := out.Verify(); e != nil {
					t.Fatal(e)
				}
				found := false
				for _, in := range out.Blocks[use].Instructions {
					if in.Op == RootClear && in.Args[0] == v {
						found = true
					}
				}
				if found != (kind == "fresh" && mode != "0") {
					t.Fatalf("incorrect clear insertion in mode %q", mode)
				}
				if found {
					ll, e := out.LowerExecutableBody()
					if e != nil || !strings.Contains(ll, "store ptr null, ptr %sir.root.") {
						t.Fatal(e, ll)
					}
				}
			}
		})
	}
}

func TestTypedCFGMaterialization(t *testing.T) {
	for _, escape := range []bool{false, true} {
		typ := ObjectType("Mixed")
		f := New("typedMixed", []Type{String, Int, Bool}, Int)
		f.Objects = map[Type]ObjectSchema{typ: {Fields: []ObjectField{{"child", String}, {"x", Int}}, Constructible: true}}
		f.Signatures = map[string]Signature{"use": NewSignature([]Type{typ}, Int)}
		f.Emit(0, Void, Root, "", 0)
		obj := f.Emit(0, typ, ScalarObjectNew, "", 0, 1)
		f.Emit(0, Void, Root, "", obj)
		a, b := f.AddBlock(), f.AddBlock()
		f.Blocks[0].End = Terminator{Kind: "cond", Value: 2, Targets: []int{a, b}}
		f.Emit(a, Void, ScalarFieldWrite, "x", obj, 1)
		var x ValueID
		if escape {
			x = f.Emit(a, Int, Call, "use", obj)
		} else {
			x = f.Emit(a, Int, FieldRead, "x", obj)
		}
		f.Blocks[a].End = Terminator{Kind: "ret", Value: x}
		y := f.Emit(b, Int, FieldRead, "x", obj)
		f.Blocks[b].End = Terminator{Kind: "ret", Value: y}
		if _, e := f.Verify(); e != nil {
			t.Fatal(e)
		}
		out := f.PromotePrivateFields()
		if out == f {
			t.Fatal("missed promotion")
		}
		ll, e := out.LowerExecutableBody()
		if e != nil {
			t.Fatal(e)
		}
		want := 0
		if escape {
			want = 1
		}
		if strings.Count(ll, "call ptr @tj_struct_direct(") != want || strings.Contains(ll, "call ptr @tj_int(") || strings.Contains(strings.Split(ll, "sir.b1:")[0], "call ptr @tj_struct_direct(") {
			t.Fatal(ll)
		}
	}
}
