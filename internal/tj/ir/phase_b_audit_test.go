package ir

import (
	"math/rand"
	"testing"
)

// This oracle explores (block, live-root-bitset) states, independently of
// the verifier's per-root traversal. A clear of a different value sharing a
// physical slot is as destructive as a second root store.
func rootStateOracle(f *Function, slots []int) bool {
	type state struct {
		b    int
		live uint64
	}
	q := []state{{0, 0}}
	seen := map[state]bool{}
	for len(q) > 0 {
		s := q[0]
		q = q[1:]
		if seen[s] {
			continue
		}
		seen[s] = true
		for _, in := range f.Blocks[s.b].Instructions {
			v := int(in.Args[0])
			for j, slot := range slots {
				if j != v && slot == slots[v] && s.live&(uint64(1)<<j) != 0 {
					return false
				}
			}
			if in.Op == Root {
				s.live |= uint64(1) << v
			} else {
				s.live &^= uint64(1) << v
			}
		}
		for _, b := range f.Blocks[s.b].End.Targets {
			q = append(q, state{b, s.live})
		}
	}
	return true
}
func TestPhaseBRootStateOracle(t *testing.T) {
	rng := rand.New(rand.NewSource(20261129))
	for trial := 0; trial < 500; trial++ {
		// Synthetic root-event graph, all blocks reachable via a chain. This
		// isolates the physical slot verifier from the typed SSA verifier.
		n := 2 + rng.Intn(5)
		f := New("audit", nil, Int)
		f.Next = ValueID(n)
		f.Blocks = make([]Block, n)
		slots := make([]int, n)
		count := 1 + rng.Intn(n)
		for i := range slots {
			if i < count {
				slots[i] = i
			} else {
				slots[i] = rng.Intn(count)
			}
		}
		for i := range f.Blocks {
			b := &f.Blocks[i]
			b.Instructions = append(b.Instructions, Instruction{Op: Root, Args: []ValueID{ValueID(i)}})
			for j := 0; j < rng.Intn(4); j++ {
				b.Instructions = append(b.Instructions, Instruction{Op: RootClear, Args: []ValueID{ValueID(rng.Intn(n))}})
			}
			if i+1 < n {
				b.End = Terminator{Kind: "cond", Targets: []int{i + 1, rng.Intn(n)}}
			} else {
				b.End = Terminator{Kind: "br", Targets: []int{rng.Intn(n)}}
			}
		}
		got, want := f.verifyPhysicalRootLayout(slots, count), rootStateOracle(f, slots)
		if got != want {
			t.Fatalf("trial=%d layout=%v got=%v want=%v", trial, slots, got, want)
		}
	}
}
func TestPhaseBSignatureSnapshot(t *testing.T) {
	var a SignatureArena
	params := []Type{ArrayType(String), Int}
	s := a.New(params, String)
	params[0] = Bool
	for i := 0; i < 128; i++ {
		a.New([]Type{MapType(Int), Bool}, Void)
	}
	if s.ParamCount() != 2 || s.Param(0) != ArrayType(String) || s.Param(1) != Int || s.Result() != String || s.Param(-1) != "" || s.Param(2) != "" {
		t.Fatal("invalid signature snapshot")
	}
	p := s.Params()
	p[0] = Float
	if s.Param(0) != ArrayType(String) {
		t.Fatal("mutable decoded signature")
	}
	f := New("sig", []Type{Int}, Int)
	if f.Signature.types != f.types {
		t.Fatal("function signature outside graph arena")
	}
	if (Signature{}).Result() != "" {
		t.Fatal("zero signature must fail closed")
	}
}

func TestPhaseBManagedPublication(t *testing.T) {
	for _, kind := range []string{"map", "field"} {
		for _, sink := range []string{"read", "return", "task", "heap", "unknown"} {
			typ := TypedMap(String, String)
			op := MapRead
			if kind == "field" {
				typ = ObjectType("AuditObject")
				op = FieldRead
			}
			result := Int
			if sink == "return" {
				result = String
			}
			f := New("audit", []Type{typ, String}, result)
			f.Objects = map[Type]ObjectSchema{ObjectType("AuditObject"): {Fields: []ObjectField{{Name: "child", Type: String}}, Constructible: true}}
			f.Signatures = map[string]Signature{"worker": NewSignature([]Type{String}, Int), "missing": NewSignature([]Type{String}, Int)}
			f.Emit(0, Void, Root, "", 0)
			f.Emit(0, Void, Root, "", 1)
			var child ValueID
			if op == FieldRead {
				child = f.Emit(0, String, op, "child", 0)
			} else {
				child = f.Emit(0, String, op, "", 0, 1)
			}
			f.Emit(0, Void, Root, "", child)
			var r ValueID
			switch sink {
			case "read":
				v := f.Emit(0, BoxType(Int), RuntimeCall, "len", child)
				f.Emit(0, Void, Root, "", v)
				r = f.Emit(0, Int, Unbox, "", v)
			case "return":
				r = child
			case "task":
				v := f.Emit(0, BoxType(Int), TaskSpawn, "worker", child)
				f.Emit(0, Void, Root, "", v)
				r = f.Emit(0, Int, Const, "1")
			case "heap":
				v := f.Emit(0, ArrayType(String), ArrayNew, "", child)
				f.Emit(0, Void, Root, "", v)
				r = f.Emit(0, Int, Const, "1")
			case "unknown":
				r = f.Emit(0, Int, Call, "missing", child)
			}
			f.Blocks[0].End = Terminator{Kind: "ret", Value: r}
			if _, err := f.Verify(); err != nil {
				t.Fatalf("%s/%s: %v", kind, sink, err)
			}
			facts := f.BorrowFacts()
			resolved := ResolveBorrowFacts(map[string][]BorrowFact{"audit": facts})
			if resolved[BorrowDependency{"audit", 0}] != (sink == "read") {
				t.Fatalf("%s/%s: facts %+v resolved %+v", kind, sink, facts, resolved)
			}
		}
	}
}
