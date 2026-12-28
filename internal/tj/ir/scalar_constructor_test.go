package ir

import (
	"strings"
	"testing"
)

func TestScalarConstructorIR(t *testing.T) {
	for _, kind := range []string{"valid", "wrong-scalar", "boxed-scalar", "wrong-reference", "arity", "unrooted-result", "unrooted-reference", "not-constructible", "no-scalar"} {
		t.Run(kind, func(t *testing.T) {
			typ := ObjectType("Pair")
			f := New("constructor", []Type{String, Int, Bool}, typ)
			fields := []ObjectField{{Name: "n", Type: Int}, {Name: "s", Type: String}}
			if kind == "no-scalar" {
				fields = []ObjectField{{Name: "n", Type: String}, {Name: "s", Type: String}}
			}
			f.Objects = map[Type]ObjectSchema{typ: {Fields: fields, Constructible: kind != "not-constructible"}}
			if kind != "unrooted-reference" {
				f.Emit(0, Void, Root, "", 0)
			}
			args := []ValueID{1, 0}
			switch kind {
			case "wrong-scalar":
				args[0] = 2
			case "wrong-reference":
				args[1] = 1
			case "arity":
				args = args[:1]
			case "no-scalar":
				args[0] = 0
			case "boxed-scalar":
				args[0] = f.Emit(0, BoxType(Int), Box, "", 1)
				f.Emit(0, Void, Root, "", args[0])
			}
			obj := f.Emit(0, typ, ScalarObjectNew, "", args...)
			if kind != "unrooted-result" {
				f.Emit(0, Void, Root, "", obj)
			}
			f.Blocks[0].End = Terminator{Kind: "ret", Value: obj}
			_, err := f.Verify()
			if (err == nil) != (kind == "valid") {
				t.Fatalf("%s: %v", kind, err)
			}
			if err != nil {
				return
			}
			body, err := f.LowerExecutableBody()
			if err != nil || !strings.Contains(body, "call ptr @tj_struct_direct(") || strings.Contains(body, "call ptr @tj_int(") {
				t.Fatalf("%s %v", body, err)
			}
			effects, err := AnalyzeEffects([]*Function{f})
			if err != nil || !effects.Functions[0].Params[0].Retain {
				t.Fatalf("constructor must retain managed reference: %+v %v", effects, err)
			}
		})
	}
}
