package ir

import (
	"math/rand"
	"strings"
	"testing"
)

func TestRootSlotsAcrossCalls(t *testing.T) {
	f := New("reuse", []Type{Int}, Int)
	f.Signatures = map[string]Signature{"consume": NewSignature([]Type{String}, Int)}
	a := f.Emit(0, String, StringNew, "first")
	f.Emit(0, Void, Root, "", a)
	f.Emit(0, Int, Call, "consume", a)
	b := f.Emit(0, String, StringNew, "second")
	f.Emit(0, Void, Root, "", b)
	y := f.Emit(0, Int, Call, "consume", b)
	f.Blocks[0].End = Terminator{Kind: "ret", Value: y}
	if _, e := f.Verify(); e != nil {
		t.Fatal(e)
	}
	body, e := f.ShortenRoots().LowerExecutableBody()
	if e != nil {
		t.Fatal(e)
	}
	if !strings.Contains(body, "%sir.gc.roots = alloca [1 x ptr]") || strings.Count(body, "store ptr null, ptr %sir.root.") != 2 {
		t.Fatal(body)
	}
	// A later call using a retained operand must inhibit clearing/reuse.
	f.Blocks[0].Instructions[len(f.Blocks[0].Instructions)-1].Args = []ValueID{a}
	body, e = f.ShortenRoots().LowerExecutableBody()
	if e != nil {
		t.Fatal(e)
	}
	if !strings.Contains(body, "%sir.gc.roots = alloca [2 x ptr]") {
		t.Fatal(body)
	}
}

// Unused returned references and unused parameters are clearable without
// moving the callee's safepoints or breaking its parameter-root prologue.
func TestUnusedManagedCallHandoff(t *testing.T) {
	f := New("handoff", []Type{String, String}, Int)
	f.Signatures = map[string]Signature{"produce": NewSignature([]Type{Int}, String), "consume": NewSignature([]Type{String}, Int)}
	f.Emit(0, Void, Root, "", 0)
	f.Emit(0, Void, Root, "", 1)
	a := f.Emit(0, Int, Call, "consume", 1)
	dead := f.Emit(0, String, Call, "produce", a)
	f.Emit(0, Void, Root, "", dead)
	live := f.Emit(0, String, Call, "produce", a)
	f.Emit(0, Void, Root, "", live)
	result := f.Emit(0, Int, Call, "consume", live)
	f.Blocks[0].End = Terminator{Kind: "ret", Value: result}
	out := f.ShortenRoots()
	if _, err := out.Verify(); err != nil {
		t.Fatal(err)
	}
	if out.Next != f.Next+4 {
		t.Fatalf("expected four dead-root clears, got %d", out.Next-f.Next)
	}
	if out.Blocks[0].Instructions[2].Op != RootClear || out.Blocks[0].Instructions[2].Args[0] != 0 {
		t.Fatal("parameter prologue was not preserved")
	}
	if out.ShortenRoots().Next != out.Next {
		t.Fatal("duplicate root clear")
	}
	body, err := out.LowerExecutableBody()
	if err != nil {
		t.Fatal(err)
	}
	if !strings.Contains(body, "%sir.gc.roots = alloca [2 x ptr]") {
		t.Fatal(body)
	}
}

// Every one of these simultaneous roots interferes. The second mask word
// must not disappear, even when a root number exceeds 63.
func TestRootColoringBeyondWord(t *testing.T) {
	f := New("wide", []Type{Bool}, Int)
	roots := make([]ValueID, 70)
	for i := range roots {
		roots[i] = f.Emit(0, String, StringNew, "text")
		f.Emit(0, Void, Root, "", roots[i])
	}
	a, b, j := f.AddBlock(), f.AddBlock(), f.AddBlock()
	f.Blocks[0].End = Terminator{Kind: "cond", Value: 0, Targets: []int{a, b}}
	for _, block := range []int{a, b} {
		for _, v := range roots {
			f.Emit(block, Void, RootClear, "", v)
		}
		f.Blocks[block].End = Terminator{Kind: "br", Targets: []int{j}}
	}
	next := f.Emit(j, String, StringNew, "after")
	f.Emit(j, Void, Root, "", next)
	f.Emit(j, Void, RootClear, "", next)
	val := f.Emit(j, Int, Const, "1")
	f.Blocks[j].End = Terminator{Kind: "ret", Value: val}
	if _, err := f.Verify(); err != nil {
		t.Fatal(err)
	}
	slots, count := f.rootSlotLayout(71)
	if count != 70 {
		t.Fatalf("wide coloring: got %d slots", count)
	}
	seen := map[int]bool{}
	for _, s := range slots[:70] {
		if seen[s] {
			t.Fatal("simultaneous roots reused")
		}
		seen[s] = true
	}
	if !seen[slots[70]] {
		t.Fatal("post-join root did not reuse")
	}
}

func TestPhysicalRootLayoutVerification(t *testing.T) {
	f := New("physical", nil, Int)
	a := f.Emit(0, String, StringNew, "a")
	f.Emit(0, Void, Root, "", a)
	b := f.Emit(0, String, StringNew, "b")
	f.Emit(0, Void, Root, "", b)
	f.Emit(0, Void, RootClear, "", a)
	f.Emit(0, Void, RootClear, "", b)
	r := f.Emit(0, Int, Const, "1")
	f.Blocks[0].End = Terminator{Kind: "ret", Value: r}
	if _, err := f.Verify(); err != nil {
		t.Fatal(err)
	}
	if f.verifyPhysicalRootLayout([]int{0, 0}, 1) {
		t.Fatal("overlapping roots accepted")
	}
	if !f.verifyPhysicalRootLayout([]int{0, 1}, 2) {
		t.Fatal("dedicated roots rejected")
	}
	if f.verifyPhysicalRootLayout([]int{0, 2}, 2) {
		t.Fatal("out-of-range slot accepted")
	}
}

// Exercise proof equivalence on arbitrary reachability graphs, including
// cyclic graphs, dead blocks, terminator uses and ignored root clears.
func TestBatchedRootFutureUses(t *testing.T) {
	rng := rand.New(rand.NewSource(71))
	for trial := 0; trial < 300; trial++ {
		n := 1 + rng.Intn(12)
		f := New("proof", nil, Int)
		f.Next = 16
		f.Blocks = make([]Block, n)
		for i := range f.Blocks {
			b := &f.Blocks[i]
			for j := 0; j < rng.Intn(10); j++ {
				op := Root
				if rng.Intn(3) == 0 {
					op = RootClear
				}
				b.Instructions = append(b.Instructions, Instruction{Op: op, Args: []ValueID{ValueID(rng.Intn(16))}})
			}
			if rng.Intn(4) == 0 {
				b.End = Terminator{Kind: "ret", Value: ValueID(rng.Intn(16))}
			} else {
				b.End = Terminator{Kind: "cond", Value: ValueID(rng.Intn(16)), Targets: []int{rng.Intn(n), rng.Intn(n)}}
			}
		}
		future := make([]bool, f.Next)
		seen := make([]bool, n)
		queue := make([]int, 0, n)
		for bi, b := range f.Blocks {
			acyclic := f.rootFutureUses(bi, future, seen, queue)
			for at := -1; at < len(b.Instructions); at++ {
				for v := ValueID(0); v < f.Next; v++ {
					local := false
					for _, in := range b.Instructions[at+1:] {
						if in.Op != RootClear && in.Args[0] == v {
							local = true
						}
					}
					got := acyclic && !future[v] && !local
					if got != f.rootCanClear(v, bi, at) {
						t.Fatalf("trial=%d block=%d value=%d at=%d", trial, bi, v, at)
					}
				}
			}
		}
	}
}

func TestDegreeFirstRootColoring(t *testing.T) {
	// The path 0--2--3--1 requires three colors in source order, but two
	// with degree-first ordering. Every interfering pair must differ.
	edges := make([]rootMask, 4)
	for _, pair := range [][2]int{{0, 2}, {2, 3}, {3, 1}} {
		a, b := pair[0], pair[1]
		edges[a][0] |= 1 << b
		edges[b][0] |= 1 << a
	}
	colors, n := colorRootsByDegree(edges)
	if n != 2 {
		t.Fatalf("expected 2 colors: %v", colors)
	}
	for i, m := range edges {
		for j := range edges {
			if m[0]&(1<<j) != 0 && colors[i] == colors[j] {
				t.Fatal("interfering roots share slot")
			}
		}
	}
}

func TestPhysicalRootDuplicateSiteFailsClosed(t *testing.T) {
	f := New("duplicate", nil, Int)
	a := f.Emit(0, String, StringNew, "a")
	f.Emit(0, Void, Root, "", a)
	f.Emit(0, Void, Root, "", a)
	if f.verifyPhysicalRootLayout([]int{0, 0}, 1) {
		t.Fatal("ambiguous duplicate site compacted")
	}
}

func TestPhysicalRootLayoutIncomplete(t *testing.T) {
	f := New("incomplete", nil, Int)
	a := f.Emit(0, String, StringNew, "a")
	f.Emit(0, Void, Root, "", a)
	b := f.Emit(0, String, StringNew, "b")
	f.Emit(0, Void, Root, "", b)
	for _, c := range []struct {
		slots []int
		count int
	}{{nil, 0}, {[]int{0}, 1}, {[]int{0, 0}, 2}} {
		if f.verifyPhysicalRootLayout(c.slots, c.count) {
			t.Fatalf("accepted incomplete layout: %+v", c)
		}
	}
}
