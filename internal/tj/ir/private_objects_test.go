package ir

import (
	"strings"
	"testing"
)

func TestPrivateStackArrayVerifier(t *testing.T) {
	for _, kind := range []string{"valid", "arity", "bad-type", "too-large", "wrong-index", "wrong-value", "return", "root", "call", "nonentry", "box"} {
		t.Run(kind, func(t *testing.T) {
			f := New("stack", []Type{Int, Int, Bool}, Int)
			typ := StackArrayType(Int, 2)
			args := []ValueID{0, 1}
			b := 0
			switch kind {
			case "arity":
				args = args[:1]
			case "bad-type":
				args[1] = 2
			case "too-large":
				typ = "stack.array.33.i64"
			case "nonentry":
				b = f.AddBlock()
				f.Blocks[0].End = Terminator{Kind: "br", Targets: []int{b}}
			}
			a := f.Emit(b, typ, StackArrayNew, "", args...)
			idx, v := ValueID(0), ValueID(1)
			if kind == "wrong-index" {
				idx = 2
			}
			if kind == "wrong-value" {
				v = 2
			}
			f.Emit(b, Void, StackArrayWrite, "", a, idx, v)
			r := f.Emit(b, Int, StackArrayRead, "", a, idx)
			switch kind {
			case "return":
				r = a
			case "root":
				f.Emit(b, Void, Root, "", a)
			case "call":
				f.Signatures = map[string]Signature{"leak": NewSignature([]Type{typ}, Int)}
				r = f.Emit(b, Int, Call, "leak", a)
			case "box":
				f.Emit(b, BoxType(Int), Box, "", a)
			}
			f.Blocks[b].End = Terminator{Kind: "ret", Value: r}
			_, err := f.Verify()
			if (err == nil) != (kind == "valid") {
				t.Fatalf("verify %s: %v", kind, err)
			}
			if err == nil {
				s, e := f.LowerBody()
				if e != nil || !strings.Contains(s, "alloca [3 x i64]") || !strings.Contains(s, "icmp ult i64") || strings.Contains(s, "@tj_array_fixed") {
					t.Fatalf("%s %v", s, e)
				}
			}
		})
	}
}

func TestPrivateObjectsTransactionalFallback(t *testing.T) {
	typ := ObjectType("Pair")
	f := New("private", []Type{Int}, Int)
	f.Objects = map[Type]ObjectSchema{typ: {Fields: []ObjectField{{"x", Int}}, Constructible: true}}
	box := f.Emit(0, BoxType(Int), Box, "", 0)
	f.Emit(0, Void, Root, "", box)
	obj := f.Emit(0, typ, ObjectNew, "", box)
	f.Emit(0, Void, Root, "", obj)
	r := f.Emit(0, Int, FieldRead, "x", obj)
	f.Blocks[0].End = Terminator{Kind: "ret", Value: r}
	before, e := f.LowerExecutableBody()
	if e != nil {
		t.Fatal(e)
	}
	out := f.ReplacePrivateObjects(nil)
	s, e := out.LowerBody()
	if e != nil || out == f || out.HasManagedRoots() || strings.Contains(s, "@tj_struct_fixed") || !strings.Contains(s, "@tj_gc_poll") {
		t.Fatalf("%s %v", s, e)
	}
	after, e := f.LowerExecutableBody()
	if e != nil || before != after {
		t.Fatal("input mutated")
	}
	f.Signatures = map[string]Signature{"opaque": NewSignature([]Type{typ}, Int)}
	r = f.Emit(0, Int, Call, "opaque", obj)
	f.Blocks[0].End.Value = r
	if f.ReplacePrivateObjects(nil) != f {
		t.Fatal("escaped object promoted")
	}
}
