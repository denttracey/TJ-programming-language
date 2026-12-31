package ir

import "testing"

func TestLoopLocalRootLifetime(t *testing.T) {
	for _, kind := range []string{"local", "live-next-block", "parameter", "other-block", "live-after"} {
		t.Run(kind, func(t *testing.T) {
			t.Setenv("TJ_COMPILER_LOOP_ROOT_LIFETIME", "1")
			f := New("loopRoot", []Type{String, Bool}, Int)
			f.Signatures = map[string]Signature{"consume": NewSignature([]Type{String}, Int)}
			f.Emit(0, Void, Root, "", 0)
			n := f.Emit(0, Int, Const, "1")
			b := f.AddBlock()
			tail := f.AddBlock()
			end := f.AddBlock()
			f.Blocks[0].End = Terminator{Kind: "br", Targets: []int{b}}
			v := ValueID(0)
			if kind != "parameter" {
				def := b
				if kind == "other-block" {
					def = 0
				}
				v = f.Emit(def, String, StringNew, "value")
				f.Emit(def, Void, Root, "", v)
			}
			f.Emit(b, Int, Call, "consume", v)
			at := len(f.Blocks[b].Instructions) - 1
			if kind == "live-after" {
				f.Emit(b, Int, Call, "consume", v)
			}
			f.Blocks[b].End = Terminator{Kind: "br", Targets: []int{tail}}
			if kind == "live-next-block" {
				f.Emit(tail, Int, Call, "consume", v)
			}
			f.Emit(tail, Void, Poll, "")
			f.Blocks[tail].End = Terminator{Kind: "cond", Value: 1, Targets: []int{b, end}}
			f.Blocks[end].End = Terminator{Kind: "ret", Value: n}
			if _, err := f.Verify(); err != nil {
				t.Fatal(err)
			}
			if ok := f.rootCanClear(v, b, at); ok != (kind == "local") {
				t.Fatalf("proof %s: %v", kind, ok)
			}
			if kind == "local" {
				// Default enables fresh definitions; the ablation must keep
				// the root until the next definition or function exit.
				t.Setenv("TJ_COMPILER_LOOP_ROOT_LIFETIME", "")
				out := f.ShortenRoots()
				if _, err := out.Verify(); err != nil {
					t.Fatal(err)
				}
				found := false
				for _, in := range out.Blocks[b].Instructions {
					if in.Op == RootClear && in.Args[0] == v {
						found = true
					}
				}
				if !found {
					t.Fatal("missing loop-local root clear")
				}
				t.Setenv("TJ_COMPILER_LOOP_ROOT_LIFETIME", "0")
				for _, in := range f.ShortenRoots().Blocks[b].Instructions {
					if in.Op == RootClear && in.Args[0] == v {
						t.Fatal("disabled loop-local proof cleared the root")
					}
				}
			}
		})
	}
}
