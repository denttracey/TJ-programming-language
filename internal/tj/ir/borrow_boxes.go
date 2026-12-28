package ir

import (
	"fmt"

	"tjlang/internal/tj/knob"
)

// BorrowBox is a verified scalar box whose only escaping-looking uses are
// synchronous calls to named parameters. Candidate formation and module
// proof resolution are separate; never consume an unresolved dependency.
type BorrowBox struct {
	ID           ValueID
	Dependencies []BorrowDependency
}

// BorrowBoxes restricts candidates to bounded, once-executed definitions.
// The experimental branch path rejects every block reachable from itself. Root operations and transparent widening are permitted;
// no user stores, returns, task publication or unknown consumers are allowed.
func (f *Function) BorrowBoxes() []BorrowBox {
	if f.Next > 512 || len(f.Blocks) == 0 {
		return nil
	}
	for _, b := range f.Blocks {
		for _, t := range b.End.Targets {
			if t == 0 {
				return nil
			}
		}
	}
	var result []BorrowBox
	blocks := 1
	if knob.CompilerBranchStackBoxes.Get() == "1" {
		blocks = len(f.Blocks)
	}
	for bi := 0; bi < blocks; bi++ {
		if bi != 0 && !f.borrowBlockOnce(bi) {
			continue
		}
		for _, box := range f.Blocks[bi].Instructions {
			if box.Op != Box || !ScalarType(BoxElem(box.Type())) || len(result) >= 16 {
				continue
			}
			aliases := make([]bool, f.Next)
			aliases[box.ID] = true
			// SSA dominance plus an explicit fixed point handles arbitrary block order.
			changed := true
			for changed {
				changed = false
				for _, b := range f.Blocks {
					for _, in := range b.Instructions {
						var from, to ValueID
						switch in.Op {
						case Widen, RootLoad:
							from, to = in.Args[0], in.ID
						case RootStore:
							from, to = in.Args[1], in.Args[0]
						default:
							continue
						}
						if aliases[from] && !aliases[to] {
							aliases[to] = true
							changed = true
						}
					}
				}
			}
			candidate := BorrowBox{ID: box.ID}
			safe := true
			for _, b := range f.Blocks {
				if b.End.Kind != "br" && b.End.Value >= 0 && b.End.Value < f.Next && aliases[b.End.Value] {
					safe = false
				}
				for _, in := range b.Instructions {
					for a, v := range in.Args {
						if !aliases[v] {
							continue
						}
						switch in.Op {
						case Root, RootClear, Widen, Unbox:
							if a != 0 {
								safe = false
							}
						case RootStore, RootLoad:
							// Only verified private GC-frame slots. Propagate all
							// stores, even on disjoint paths, before checking uses.
						case Call:
							candidate.Dependencies = append(candidate.Dependencies, BorrowDependency{Target: DirectCallSymbol(in.Literal), Parameter: a})
						default:
							safe = false
						}
					}
				}
			}
			if safe && len(candidate.Dependencies) > 0 {
				result = append(result, candidate)
			}
		}
	}
	return result
}

// Any return path to this definition would reuse a stack cell while an old
// alias may remain live. Reject cycles conservatively, including self edges.
func (f *Function) borrowBlockOnce(start int) bool {
	seen := make([]bool, len(f.Blocks))
	queue := []int{start}
	seen[start] = true
	for head := 0; head < len(queue); head++ {
		for _, target := range f.Blocks[queue[head]].End.Targets {
			if target < 0 || target >= len(f.Blocks) || target == start {
				return false
			}
			if !seen[target] {
				seen[target] = true
				queue = append(queue, target)
			}
		}
	}
	return true
}

// PromoteBorrowBoxes rewrites structured target records, never rendered LLVM.
// Keep the existing roots/polls: the collector looks up registered heap
// addresses and ignores pointer-free stack cells. Entry allocation bounds
// storage and preserves alignment across all runtime ABIs.
func (b *TargetBody) PromoteBorrowBoxes(candidates []BorrowBox, safe map[BorrowDependency]bool) int {
	eligible := map[string]bool{}
	for _, c := range candidates {
		ok := len(c.Dependencies) > 0
		for _, d := range c.Dependencies {
			ok = ok && safe[d]
		}
		if ok {
			eligible[fmt.Sprintf("%%sir.v%d", c.ID)] = true
		}
	}
	if len(eligible) == 0 {
		return 0
	}
	prefix := []TargetRecord{}
	mirrors := map[string]string{}
	slots := map[string]int{}
	if knob.CompilerStackRootElision.Get() == "1" {
		for _, r := range b.Records {
			f := r.Fields
			if r.Kind == canonicalGEP && len(f) == 6 && f[2] == "ptr" && f[3] == "%sir.gc.roots" && f[4] == "i64" {
				slots[f[5]]++
				if len(f[0]) >= len("%sir.root.") && f[0][:len("%sir.root.")] == "%sir.root." {
					mirrors[f[0]] = f[5]
				}
			}
		}
	}
	promoted := map[string]bool{}
	for i, r := range b.Records {
		if r.Kind != TargetCall || r.Type != "ptr" || !eligible[r.Result] || len(r.Args) != 1 {
			continue
		}
		switch r.Target {
		case "tj_int", "tj_float", "tj_bool":
		default:
			continue
		}
		prefix = append(prefix, TargetRecord{Kind: canonicalStackBox, Fields: []string{r.Result}})
		promoted[r.Result] = true
		b.Records[i] = TargetRecord{Kind: TargetCall, Type: "void", Target: "tj_scalar_stack_" + r.Target[3:], Args: []TargetArg{{"ptr", r.Result}, r.Args[0]}}
	}
	if len(prefix) > 0 {
		for i, r := range b.Records {
			f := r.Fields
			if r.Kind == canonicalStore && len(f) == 3 && f[0] == "ptr" && promoted[f[1]] {
				if slot, ok := mirrors[f[2]]; ok && slots[slot] == 1 {
					b.Records[i] = TargetRecord{Kind: canonicalComment, Fields: []string{"; verified stack scalar: redundant GC mirror omitted"}}
				}
			}
		}
		b.Records = append(prefix, b.Records...)
	}
	return len(prefix)
}
