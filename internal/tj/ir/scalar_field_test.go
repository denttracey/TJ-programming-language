package ir

import (
	"strings"
	"testing"
)

func TestScalarFieldIR(t *testing.T) {
	for _, kind := range []string{"valid", "wrong-type", "unknown-field", "unrooted", "arity", "boxed"} {
		t.Run(kind, func(t *testing.T) {
			obj := ObjectType("Record")
			f := New("scalarField", []Type{obj, Int, Bool}, Int)
			f.Objects = map[Type]ObjectSchema{obj: {Fields: []ObjectField{{Name: "n", Type: Int}}, Constructible: true}}
			if kind != "unrooted" {
				f.Emit(0, Void, Root, "", 0)
			}
			field, value := "n", ValueID(1)
			if kind == "wrong-type" {
				value = 2
			}
			if kind == "unknown-field" {
				field = "missing"
			}
			if kind == "boxed" {
				value = f.Emit(0, BoxType(Int), Box, "", 1)
				f.Emit(0, Void, Root, "", value)
			}
			if kind == "arity" {
				f.Emit(0, Void, ScalarFieldWrite, field, 0)
			} else {
				f.Emit(0, Void, ScalarFieldWrite, field, 0, value)
			}
			f.Blocks[0].End = Terminator{Kind: "ret", Value: 1}
			_, err := f.Verify()
			if (err == nil) != (kind == "valid") {
				t.Fatalf("%s: %v", kind, err)
			}
			if err == nil {
				body, err := f.LowerExecutableBody()
				if err != nil || !strings.Contains(body, "call void @tj_field_set_int_raw(") || strings.Contains(body, "call ptr @tj_int(") {
					t.Fatalf("%s %v", body, err)
				}
				effects, err := AnalyzeEffects([]*Function{f})
				if err != nil || len(effects.Functions[0].Params[0].Writes) != 1 || effects.Functions[0].Params[0].Writes[0] != "n" {
					t.Fatalf("effects %+v %v", effects, err)
				}
			}
		})
	}
}
