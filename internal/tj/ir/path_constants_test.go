package ir

import "testing"

func TestPathComparisonImplication(t *testing.T) {
	ops := []Op{Eq, Ne, Lt, Le, Gt, Ge}
	eval := func(op Op, x, y int64) bool {
		switch op {
		case Eq:
			return x == y
		case Ne:
			return x != y
		case Lt:
			return x < y
		case Le:
			return x <= y
		case Gt:
			return x > y
		case Ge:
			return x >= y
		}
		panic(op)
	}
	xs := []int64{-9223372036854775808, -1000001, -1000000, -11, -10, -9, -1, 0, 1, 9, 10, 11, 1000000, 1000001, 9223372036854775807}
	bounds := []int64{-1000000, -10, 0, 10, 1000000}
	for _, kOp := range ops {
		for _, wOp := range ops {
			for _, k := range bounds {
				for _, w := range bounds {
					for _, truth := range []bool{false, true} {
						got, known := pathCompareImplication(kOp, k, truth, wOp, w)
						if !known {
							continue
						}
						for _, x := range xs {
							if eval(kOp, x, k) == truth && eval(wOp, x, w) != got {
								t.Fatalf("invalid implication: %d %s %d=%v, %s %d=%v", x, kOp, k, truth, wOp, w, got)
							}
						}
					}
				}
			}
		}
	}
}

func TestCompactCloneDropsDeadArguments(t *testing.T) {
	f := New("pick", []Type{Int, Int, Bool}, Int)
	yes, no := f.AddBlock(), f.AddBlock()
	f.Blocks[0].End = Terminator{Kind: "cond", Value: 2, Targets: []int{yes, no}}
	f.Blocks[yes].End = Terminator{Kind: "ret", Value: 0}
	f.Blocks[no].End = Terminator{Kind: "ret", Value: 1}
	c := cloneWithConstants(f, map[int]Instruction{2: {Op: Const, typeRef: standaloneInstructionType(Bool), Literal: "1"}})
	c, keep := compactClone(c)
	if len(keep) != 1 || keep[0] != 0 || c.ParamCount() != 1 {
		t.Fatalf("kept %v; params %v", keep, c.Params())
	}
	if _, err := c.Verify(); err != nil {
		t.Fatal(err)
	}
	if f.ParamCount() != 3 || len(f.Blocks) != 3 {
		t.Fatal("source graph mutated")
	}
}
