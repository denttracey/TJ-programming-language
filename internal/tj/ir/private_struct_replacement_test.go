package ir

import (
	"strings"
	"testing"
)

func TestPrivateRecordReuse(t *testing.T) {
	for _, kind := range []string{"private", "branch-before", "after", "branch-after", "backedge", "duplicate", "pass", "field-mutation", "handler"} {
		t.Run(kind, func(t *testing.T) {
			pair := ObjectType("Pair")
			array := ArrayType(pair)
			f := New("reuse", []Type{Int, Bool}, Int)
			f.Objects = map[Type]ObjectSchema{pair: {Constructible: true, Fields: []ObjectField{{"a", Int}, {"ok", Bool}}}}
			f.Signatures = map[string]Signature{"retain": NewSignature([]Type{pair}, Int)}
			rows := f.Emit(0, array, ArrayNew, "")
			f.Emit(0, Void, Root, "", rows)
			ctor := f.Emit(0, pair, ScalarObjectNew, "", 0, 1)
			f.Emit(0, Void, Root, "", ctor)
			push := f.Emit(0, Unit, RuntimeCall, "push", rows, ctor)
			f.Emit(0, Void, Root, "", push)
			if kind == "duplicate" {
				push = f.Emit(0, Unit, RuntimeCall, "push", rows, ctor)
				f.Emit(0, Void, Root, "", push)
			}
			old := f.Emit(0, pair, ArrayRead, "raw", rows, 0)
			f.Emit(0, Void, Root, "", old)
			if kind == "pass" {
				f.Emit(0, Int, Call, "retain", old)
			}
			if kind == "field-mutation" {
				f.Emit(0, Void, ScalarFieldWrite, "a", old, 0)
			}
			if kind == "handler" {
				f.Emit(0, Bool, ErrorPending, "")
			}
			replace := func(b int) {
				v := f.Emit(b, pair, ScalarObjectNew, "", 0, 1)
				f.Emit(b, Void, Root, "", v)
				f.Emit(b, Void, ArrayWrite, "raw", rows, 0, v)
			}
			switch kind {
			case "branch-before", "branch-after":
				left, right, join := f.AddBlock(), f.AddBlock(), f.AddBlock()
				f.Blocks[0].End = Terminator{Kind: "cond", Value: 1, Targets: []int{left, right}}
				if kind == "branch-before" {
					f.Emit(left, Int, FieldRead, "a", old)
				}
				replace(left)
				f.Blocks[left].End = Terminator{Kind: "br", Targets: []int{join}}
				f.Blocks[right].End = Terminator{Kind: "br", Targets: []int{join}}
				v := ValueID(0)
				if kind == "branch-after" {
					v = f.Emit(join, Int, FieldRead, "a", old)
				}
				f.Blocks[join].End = Terminator{Kind: "ret", Value: v}
			case "backedge":
				head, loop, exit := f.AddBlock(), f.AddBlock(), f.AddBlock()
				f.Blocks[0].End = Terminator{Kind: "br", Targets: []int{head}}
				f.Emit(head, Void, Poll, "")
				f.Blocks[head].End = Terminator{Kind: "cond", Value: 1, Targets: []int{loop, exit}}
				f.Emit(loop, Int, FieldRead, "a", old)
				replace(loop)
				f.Blocks[loop].End = Terminator{Kind: "br", Targets: []int{head}}
				f.Blocks[exit].End = Terminator{Kind: "ret", Value: 0}
			default:
				v := f.Emit(0, Int, FieldRead, "a", old)
				replace(0)
				if kind == "after" {
					v = f.Emit(0, Int, FieldRead, "a", old)
				}
				f.Blocks[0].End = Terminator{Kind: "ret", Value: v}
			}
			before, err := f.LowerExecutableBody()
			if err != nil {
				t.Fatal(err)
			}
			out := f.reusePrivateStructArray()
			promoted := kind == "private" || kind == "branch-before"
			if (out != f) != promoted {
				t.Fatalf("unexpected reuse: %s", kind)
			}
			if promoted {
				ll, err := out.LowerExecutableBody()
				if err != nil || strings.Count(ll, "call ptr @tj_struct_direct(") != 1 ||
					strings.Contains(ll, "@tj_array_set_ref_raw(") ||
					!strings.Contains(ll, "@tj_field_set_int_raw(") || !strings.Contains(ll, "@tj_field_set_bool_raw(") {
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
