package ir

import (
	"math/rand"
	"testing"
)

// Compare the compact tree with a deliberately independent iterative set
// intersection oracle, on cyclic, acyclic and irreducible reachable graphs.
func TestCompactDominatorsAgainstSets(t *testing.T) {
	r := rand.New(rand.NewSource(417))
	for trial := 0; trial < 300; trial++ {
		n := 2 + r.Intn(70)
		f := New("random", nil, Int)
		for len(f.Blocks) < n {
			f.AddBlock()
		}
		for i := 0; i < n-1; i++ {
			next := i + 1
			f.Blocks[i].End = Terminator{Kind: "br", Targets: []int{next}}
			alt := 1 + r.Intn(n-1)
			if alt != next && r.Intn(4) != 0 {
				f.Blocks[i].End = Terminator{Kind: "cond", Targets: []int{next, alt}}
			}
		}
		f.Blocks[n-1].End = Terminator{Kind: "ret"}
		cfg, err := f.ControlFlow()
		if err != nil {
			t.Fatal(err)
		}
		sets := make([][]bool, n)
		for i := range sets {
			sets[i] = make([]bool, n)
			for j := range sets[i] {
				sets[i][j] = i != 0 || j == 0
			}
		}
		for changed := true; changed; {
			changed = false
			for i := 1; i < n; i++ {
				for j := 0; j < n; j++ {
					v := true
					for _, p := range cfg.Pred[i] {
						v = v && sets[p][j]
					}
					v = v || i == j
					if v != sets[i][j] {
						sets[i][j] = v
						changed = true
					}
				}
			}
		}
		for i := 0; i < n; i++ {
			for j := 0; j < n; j++ {
				got := cfg.Enter[j] <= cfg.Enter[i] && cfg.Leave[i] <= cfg.Leave[j]
				if got != sets[i][j] {
					t.Fatalf("trial %d: %d dominates %d: got %v want %v", trial, j, i, got, sets[i][j])
				}
			}
		}
	}
}
