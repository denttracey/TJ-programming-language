package ir

import (
	"strings"
	"testing"
)

func TestVerifyAndLower(t *testing.T) {
	f := New("choose", []Type{Int, Int}, Int)
	c := f.Emit(0, Bool, Lt, "", 0, 1)
	a := f.AddBlock()
	b := f.AddBlock()
	f.Blocks[0].End = Terminator{"cond", c, []int{a, b}}
	v := f.Emit(a, Int, Add, "", 0, 1)
	f.Blocks[a].End = Terminator{Kind: "ret", Value: v}
	f.Blocks[b].End = Terminator{Kind: "ret", Value: 1}
	uses, e := f.Verify()
	if e != nil || uses[0] != 2 {
		t.Fatalf("uses=%v err=%v", uses, e)
	}
	if err := f.VerifyFast(); err != nil {
		t.Fatal(err)
	}
	s, e := f.LowerBody()
	if e != nil || !strings.Contains(s, "br i1 %sir.v2, label %sir.b1, label %sir.b2") {
		t.Fatalf("%s %v", s, e)
	}
	f.Blocks[b].End.Value = v
	if _, e = f.Verify(); e == nil {
		t.Fatal("accepted cross-block use")
	}
}
func TestInvalidIR(t *testing.T) {
	for _, kind := range []string{"undefined", "type", "duplicate", "bad-target", "unreachable", "missing-end", "literal", "return"} {
		t.Run(kind, func(t *testing.T) {
			f := New("f", []Type{Int}, Int)
			v := f.Emit(0, Int, Add, "", 0, 0)
			f.Blocks[0].End = Terminator{Kind: "ret", Value: v}
			switch kind {
			case "undefined":
				f.Blocks[0].Instructions[0].Args[0] = 90
			case "type":
				f.Blocks[0].Instructions[0].typeRef = f.instructionType(Bool)
			case "duplicate":
				f.Blocks[0].Instructions[0].ID = 0
			case "bad-target":
				f.Blocks[0].End = Terminator{"cond", v, []int{0, 99}}
			case "unreachable":
				f.AddBlock()
			case "missing-end":
				f.Blocks[0].End = Terminator{}
			case "literal":
				f.Blocks[0].Instructions[0] = Instruction{ID: v, typeRef: standaloneInstructionType(Int), Op: Const, Literal: "9223372036854775808"}
			case "return":
				f.Blocks[0].End.Value = 90
			}
			if _, e := f.Verify(); e == nil {
				t.Fatal("accepted invalid IR")
			} else if fast := f.VerifyFast(); fast == nil || fast.Error() != e.Error() {
				t.Fatalf("fast verifier diagnostic %v differs from %v", fast, e)
			}
		})
	}
}

func TestMemoryCallAndIndex(t *testing.T) {
	f := New("memory", []Type{Int}, Int)
	f.Signatures = map[string]Signature{"callee": NewSignature([]Type{Int}, Int)}
	slot := f.Emit(0, StackInt, Alloca, "")
	f.Emit(0, Void, Store, "", slot, 0)
	loaded := f.Emit(0, Int, Load, "", slot)
	result := f.Emit(0, Int, Call, "callee", loaded)
	f.Blocks[0].End = Terminator{Kind: "ret", Value: result}
	idx, e := f.BuildIndex()
	if e != nil || len(idx.Definitions) != 5 || len(idx.Uses[slot]) != 2 || len(idx.Calls) != 1 || idx.Calls[0] != "callee" || idx.Uses[slot][0] != (Site{0, 1, 0}) {
		t.Fatalf("%+v %v", idx, e)
	}
	body, e := f.LowerBody()
	if e != nil || !strings.Contains(body, "%sir.v4 = call i64 @tj_fn_callee(i64 %sir.v3)") {
		t.Fatalf("%s %v", body, e)
	}
	for _, kind := range []string{"uninitialized", "call-unknown", "call-arity", "call-type", "void-use", "missing-id"} {
		t.Run(kind, func(t *testing.T) {
			g := New("bad", []Type{Int}, Int)
			g.Signatures = f.Signatures
			var v ValueID
			switch kind {
			case "uninitialized":
				s := g.Emit(0, StackInt, Alloca, "")
				v = g.Emit(0, Int, Load, "", s)
			case "call-unknown":
				v = g.Emit(0, Int, Call, "unknown", 0)
			case "call-arity":
				v = g.Emit(0, Int, Call, "callee")
			case "call-type":
				c := g.Emit(0, Bool, Eq, "", 0, 0)
				v = g.Emit(0, Int, Call, "callee", c)
			case "void-use":
				s := g.Emit(0, StackInt, Alloca, "")
				v = g.Emit(0, Void, Store, "", s, 0)
			case "missing-id":
				g.Next++
			}
			g.Blocks[0].End = Terminator{Kind: "ret", Value: v}
			if _, e := g.Verify(); e == nil {
				t.Fatal("accepted invalid IR")
			}
		})
	}
}

func TestManagedRootsAndControlFlow(t *testing.T) {
	for _, kind := range []string{"valid", "missing-param-root", "missing-box-root", "wrong-root", "wrong-index", "wrong-element", "missing-array-root", "cycle-without-poll", "cycle-with-poll"} {
		t.Run(kind, func(t *testing.T) {
			f := New("managed", []Type{ArrayType(Int), Int}, Int)
			if kind != "missing-param-root" {
				f.Emit(0, Void, Root, "", 0)
			}
			box := f.Emit(0, BoxType(Int), Box, "", 1)
			if kind != "missing-box-root" {
				v := box
				if kind == "wrong-root" {
					v = 0
				}
				f.Emit(0, Void, Root, "", v)
			}
			at := ArrayType(Int)
			if kind == "wrong-element" {
				at = ArrayType(Float)
			}
			array := f.Emit(0, at, ArrayNew, "", box)
			if kind != "missing-array-root" {
				f.Emit(0, Void, Root, "", array)
			}
			index := box
			if kind == "wrong-index" {
				index = 1
			}
			result := f.Emit(0, Int, ArrayRead, "", array, index)
			f.Blocks[0].End = Terminator{Kind: "ret", Value: result}
			if strings.HasPrefix(kind, "cycle-") {
				b := f.AddBlock()
				f.Blocks[0].End = Terminator{Kind: "br", Targets: []int{b}}
				if kind == "cycle-with-poll" {
					f.Emit(b, Void, Poll, "")
				}
				f.Blocks[b].End = Terminator{Kind: "br", Targets: []int{b}}
			}
			_, err := f.Verify()
			want := kind == "valid" || kind == "cycle-with-poll"
			if (err == nil) != want {
				t.Fatalf("%s: %v", kind, err)
			}
			if kind == "valid" {
				body, err := f.LowerExecutableBody()
				if err != nil || !strings.Contains(body, "%sir.gc.roots = alloca [3 x ptr]") || !strings.Contains(body, "@tj_index_int(ptr") || !strings.Contains(body, "@tj_gc_leave(ptr %sir.gc.frame)") {
					t.Fatalf("%s %v", body, err)
				}
			}
		})
	}
}

func TestPhiEdgeDominance(t *testing.T) {
	f := New("phi", []Type{Bool, Int}, Int)
	yes, no, join := f.AddBlock(), f.AddBlock(), f.AddBlock()
	f.Blocks[0].End = Terminator{Kind: "cond", Value: 0, Targets: []int{yes, no}}
	a := f.Emit(yes, Int, Add, "", 1, 1)
	b := f.Emit(no, Int, Sub, "", 1, 1)
	f.Blocks[yes].End = Terminator{Kind: "br", Targets: []int{join}}
	f.Blocks[no].End = Terminator{Kind: "br", Targets: []int{join}}
	p := f.EmitPhi(join, Int, []ValueID{a, b}, []int{yes, no})
	f.Blocks[join].End = Terminator{Kind: "ret", Value: p}
	if _, err := f.Verify(); err != nil {
		t.Fatal(err)
	}
	f.Blocks[join].Instructions[0].Args[0] = b
	if _, err := f.Verify(); err == nil {
		t.Fatal("phi accepted value from wrong predecessor")
	}
}

func TestFoldPrivateArrays(t *testing.T) {
	for _, kind := range []string{"constant", "dynamic", "escape"} {
		t.Run(kind, func(t *testing.T) {
			ret := Int
			if kind == "escape" {
				ret = ArrayType(Int)
			}
			f := New("private", []Type{Int}, ret)
			b := f.Emit(0, BoxType(Int), Box, "", 0)
			f.Emit(0, Void, Root, "", b)
			a := f.Emit(0, ArrayType(Int), ArrayNew, "", b)
			f.Emit(0, Void, Root, "", a)
			result := a
			if kind != "escape" {
				i := ValueID(0)
				if kind == "constant" {
					i = f.Emit(0, Int, Const, "0")
				}
				ix := f.Emit(0, BoxType(Int), Box, "", i)
				f.Emit(0, Void, Root, "", ix)
				result = f.Emit(0, Int, ArrayRead, "", a, ix)
			}
			f.Blocks[0].End = Terminator{Kind: "ret", Value: result}
			if _, e := f.Verify(); e != nil {
				t.Fatal(e)
			}
			folded := f.FoldPrivateArrays()
			if kind == "constant" {
				if folded.HasManagedRoots() || folded.Blocks[0].End.Value != 0 {
					t.Fatal("constant private read was not folded")
				}
				if !f.HasManagedRoots() {
					t.Fatal("original graph mutated")
				}
			} else if folded != f {
				t.Fatal("escaping or dynamic array incorrectly folded")
			}
		})
	}
}

func TestTypedIntToFloat(t *testing.T) {
	f := New("widen", []Type{Int}, Float)
	v := f.Emit(0, Float, IntToFloat, "", 0)
	f.Blocks[0].End = Terminator{Kind: "ret", Value: v}
	body, err := f.LowerBody()
	if err != nil || !strings.Contains(body, "sitofp i64 %arg0 to double") {
		t.Fatalf("%s: %v", body, err)
	}
	f.Signature = NewSignature([]Type{Bool}, Float)
	if _, err = f.Verify(); err == nil {
		t.Fatal("accepted bool-to-float conversion")
	}
	f.Signature = NewSignature([]Type{Int}, Float)
	f.Blocks[0].Instructions[0].Args = nil
	if _, err = f.Verify(); err == nil {
		t.Fatal("accepted missing conversion operand")
	}
}

func TestCheckedNominalWiden(t *testing.T) {
	child, parent, unrelated := ObjectType("Child"), ObjectType("Parent"), ObjectType("Other")
	for _, target := range []Type{parent, unrelated} {
		f := New("nominal", []Type{child}, target)
		f.Objects = map[Type]ObjectSchema{child: {Upcasts: []Type{parent}}, parent: {}, unrelated: {}}
		f.Emit(0, Void, Root, "", 0)
		v := f.Emit(0, target, Widen, "", 0)
		f.Emit(0, Void, Root, "", v)
		f.Blocks[0].End = Terminator{Kind: "ret", Value: v}
		_, err := f.Verify()
		if (err == nil) != (target == parent) {
			t.Fatalf("checked nominal widening to %s: %v", target, err)
		}
	}
}

func TestEmitSnapshotsNumericOperands(t *testing.T) {
	f := New("snapshot", []Type{Int, Int}, Int)
	args := []ValueID{0, 1}
	preds := []int{1, 2}
	f.EmitPhi(0, Int, args, preds)
	args[0] = 99
	preds[0] = 99
	ins := f.Blocks[0].Instructions[0]
	if ins.Args[0] != 0 || ins.Incoming[0] != 1 {
		t.Fatal("mutable operand input aliases IR")
	}
}
