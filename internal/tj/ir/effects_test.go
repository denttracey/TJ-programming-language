package ir

import (
	"reflect"
	"testing"
)

func TestEffectComponents(t *testing.T) {
	// 0 -> 1 <-> 2 -> 3; 4 is disconnected. Every SCC is callee-first.
	edges := [][]int{{1}, {2}, {1, 3}, nil, nil}
	want := [][]int{{3}, {1, 2}, {0}, {4}}
	if got := effectComponents(edges); !reflect.DeepEqual(got, want) {
		t.Fatalf("SCC order: %v, want %v", got, want)
	}
	// A long chain must not depend on the native recursion stack or an iteration cap.
	const n = 2048
	chain := make([][]int, n)
	for i := 0; i < n-1; i++ {
		chain[i] = []int{i + 1}
	}
	groups := effectComponents(chain)
	if len(groups) != n {
		t.Fatalf("chain has %d SCCs", len(groups))
	}
	for i, g := range groups {
		if len(g) != 1 || g[0] != n-1-i {
			t.Fatalf("bad chain SCC %d: %v", i, g)
		}
	}
}

func TestEffectModuleValidation(t *testing.T) {
	a := New("a", []Type{Int}, Int)
	a.Signatures = map[string]Signature{"b": NewSignature([]Type{Int}, Int)}
	v := a.Emit(0, Int, Call, "b", 0)
	a.Blocks[0].End = Terminator{Kind: "ret", Value: v}
	b := New("b", []Type{Bool}, Bool)
	b.Blocks[0].End = Terminator{Kind: "ret", Value: 0}
	if _, err := AnalyzeEffects([]*Function{a, b}); err == nil {
		t.Fatal("accepted inconsistent direct-call signature")
	}
	if _, err := AnalyzeEffects([]*Function{a, a}); err == nil {
		t.Fatal("accepted duplicate body")
	}
	m, err := AnalyzeEffects([]*Function{a})
	if err != nil || !m.Functions[0].Opaque {
		t.Fatalf("missing body did not fail closed: %+v %v", m, err)
	}
	a.Blocks[0].End.Value = 90
	if _, err := AnalyzeEffects([]*Function{a}); err == nil {
		t.Fatal("accepted malformed body")
	}
}
