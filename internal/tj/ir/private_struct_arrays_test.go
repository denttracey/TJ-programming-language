package ir

import (
	"strings"
	"testing"
)

func TestReadOnlyStructArrayProjection(t *testing.T) {
	for _, kind := range []string{"private", "branch", "fresh-write", "fresh-write-handler", "write-element", "write-field", "pass-array", "pass-item", "return-item", "widen", "reuse-owner", "unused-read"} {
		t.Run(kind, func(t *testing.T) {
			pair := ObjectType("Pair")
			array := ArrayType(pair)
			result := Int
			if kind == "return-item" {
				result = pair
			}
			f := New("project", []Type{Int, Bool}, result)
			f.Objects = map[Type]ObjectSchema{pair: {Constructible: true, Fields: []ObjectField{{"a", Int}, {"ok", Bool}}}}
			f.Signatures = map[string]Signature{
				"arrayCall": NewSignature([]Type{array}, Int),
				"itemCall":  NewSignature([]Type{pair}, Int),
			}
			one := f.Emit(0, pair, ScalarObjectNew, "", 0, 1)
			f.Emit(0, Void, Root, "", one)
			two := f.Emit(0, pair, ScalarObjectNew, "", 0, 1)
			f.Emit(0, Void, Root, "", two)
			rows := f.Emit(0, array, ArrayNew, "", one, two)
			f.Emit(0, Void, Root, "", rows)
			item := f.Emit(0, pair, ArrayRead, "raw", rows, 0)
			f.Emit(0, Void, Root, "", item)
			b := 0
			if kind == "branch" {
				b = f.AddBlock()
				other := f.AddBlock()
				f.Blocks[0].End = Terminator{Kind: "cond", Value: 1, Targets: []int{b, other}}
				f.Blocks[other].End = Terminator{Kind: "ret", Value: 0}
			}
			v := ValueID(0)
			if kind != "unused-read" {
				v = f.Emit(b, Int, FieldRead, "a", item)
				f.Emit(b, Bool, FieldRead, "ok", item)
			}
			switch kind {
			case "write-element":
				f.Emit(b, Void, ArrayWrite, "raw", rows, 0, one)
			case "fresh-write", "fresh-write-handler":
				ctor := f.Emit(b, pair, ScalarObjectNew, "", 0, 1)
				f.Emit(b, Void, Root, "", ctor)
				f.Emit(b, Void, ArrayWrite, "raw", rows, 0, ctor)
				if kind == "fresh-write-handler" {
					f.Emit(b, Bool, ErrorPending, "")
				}
				// This use must retain the pre-replacement snapshot.
				v = f.Emit(b, Int, FieldRead, "a", item)
			case "write-field":
				f.Emit(b, Void, ScalarFieldWrite, "a", item, 0)
			case "pass-array":
				v = f.Emit(b, Int, Call, "arrayCall", rows)
			case "pass-item":
				v = f.Emit(b, Int, Call, "itemCall", item)
			case "return-item":
				v = item
			case "widen":
				any := f.Emit(b, Any, Widen, "", item)
				f.Emit(b, Void, Root, "", any)
			case "reuse-owner":
				v = f.Emit(b, Int, FieldRead, "a", one)
			}
			f.Blocks[b].End = Terminator{Kind: "ret", Value: v}
			before, err := f.LowerExecutableBody()
			if err != nil {
				t.Fatal(err)
			}
			out := f.projectPrivateStructArray()
			promoted := kind == "private" || kind == "branch" || kind == "fresh-write"
			if (out != f) != promoted {
				t.Fatalf("unexpected projection: %s", kind)
			}
			if promoted {
				ll, err := out.LowerExecutableBody()
				checks := 2
				if kind == "fresh-write" {
					checks = 5
				}
				if err != nil || strings.Contains(ll, "@tj_struct_direct(") ||
					strings.Contains(ll, "@tj_array_fixed(") || strings.Contains(ll, "@tj_array_index_ref_raw(") ||
					!strings.Contains(ll, "alloca [3 x i64]") || !strings.Contains(ll, "alloca [3 x i1]") ||
					strings.Count(ll, "@tj_check_array_bounds(") != checks {
					t.Fatalf("%v %s", err, ll)
				}
			}
			after, err := f.LowerExecutableBody()
			if err != nil || before != after {
				t.Fatal("input modified")
			}
		})
	}
}
