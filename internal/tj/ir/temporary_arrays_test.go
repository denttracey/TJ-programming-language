package ir

import (
	"strings"
	"testing"
)

// Both raw and boxed array uses must remain type-checked. A byte read uses
// an integer index; raw maps, text and wrong-width keys are not admitted.
func TestRawByteSequenceRead(t *testing.T) {
	for _, tc := range []struct {
		seq, key, result Type
		ok               bool
	}{
		{Bytes, Int, Int, true}, {ByteArray, Int, Int, true},
		{ArrayType(Int), Int, Int, true}, {String, Int, String, false},
		{Bytes, BoxType(Int), Int, false}, {Bytes, Int, Float, false},
		{MapType(Int), Int, Int, false},
	} {
		f := New("rawRead", []Type{tc.seq, tc.key}, tc.result)
		f.Emit(0, Void, Root, "", 0)
		if ManagedType(tc.key) {
			f.Emit(0, Void, Root, "", 1)
		}
		r := f.Emit(0, tc.result, ArrayRead, "raw", 0, 1)
		if ManagedType(tc.result) {
			f.Emit(0, Void, Root, "", r)
		}
		f.Blocks[0].End = Terminator{Kind: "ret", Value: r}
		if e := f.VerifyFast(); (e == nil) != tc.ok {
			t.Fatalf("%+v: %v", tc, e)
		}
	}
}

func TestRawPrivateArrayProof(t *testing.T) {
	for _, kind := range []string{"private", "branch", "returned", "call", "widen", "nonentry"} {
		t.Run(kind, func(t *testing.T) {
			typ := ArrayType(Int)
			result := Int
			if kind == "returned" {
				result = typ
			}
			f := New("temporary", []Type{Int, Bool}, result)
			f.Signatures = map[string]Signature{"escape": NewSignature([]Type{typ}, Int)}
			b := 0
			if kind == "nonentry" {
				b = f.AddBlock()
				f.Blocks[0].End = Terminator{Kind: "br", Targets: []int{b}}
			}
			obj := f.Emit(b, typ, ArrayNew, "raw", 0, 0)
			f.Emit(b, Void, Root, "", obj)
			if kind == "branch" {
				b = f.AddBlock()
				other := f.AddBlock()
				f.Blocks[0].End = Terminator{Kind: "cond", Value: 1, Targets: []int{b, other}}
				f.Blocks[other].End = Terminator{Kind: "ret", Value: 0}
			}
			f.Emit(b, Void, ArrayWrite, "raw", obj, 0, 0)
			r := f.Emit(b, Int, ArrayRead, "raw", obj, 0)
			switch kind {
			case "returned":
				r = obj
			case "call":
				r = f.Emit(b, Int, Call, "escape", obj)
			case "widen":
				v := f.Emit(b, Any, Widen, "", obj)
				f.Emit(b, Void, Root, "", v)
			}
			f.Blocks[b].End = Terminator{Kind: "ret", Value: r}
			old, err := f.LowerExecutableBody()
			if err != nil {
				t.Fatal(err)
			}
			out := f.PromoteExtendedArrays()
			promoted := kind == "private" || kind == "branch"
			if (out != f) != promoted {
				t.Fatalf("unexpected promotion: %s", kind)
			}
			if promoted {
				s, err := out.LowerExecutableBody()
				if err != nil || !strings.Contains(s, "alloca [3 x i64]") ||
					!strings.Contains(s, "call void @tj_check_array_bounds(") ||
					strings.Contains(s, "call ptr @tj_array_int_fixed(") {
					t.Fatalf("%v %s", err, s)
				}
			}
			after, err := f.LowerExecutableBody()
			if err != nil || after != old {
				t.Fatal("input graph changed")
			}
		})
	}
}
