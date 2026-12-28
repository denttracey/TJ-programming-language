package ir

// PruneUnreachable removes syntactically generated blocks with no path from
// entry (for example a loop post after an unconditional break). It never
// folds a conditional or removes an edge between reachable blocks. The dense
// SSA and phi remaps are checked by the caller's normal verifier.
func (f *Function) PruneUnreachable() bool {
	n := len(f.Blocks)
	if n == 0 {
		return false
	}
	live := make([]bool, n)
	live[0] = true
	queue := []int{0}
	for i := 0; i < len(queue); i++ {
		for _, t := range f.Blocks[queue[i]].End.Targets {
			if t <= 0 || t >= n {
				return false
			}
			if !live[t] {
				live[t] = true
				queue = append(queue, t)
			}
		}
	}
	if len(queue) == n {
		return false
	}
	out := *f
	out.types = nil
	out.operands = wordSlab[ValueID]{}
	out.predecessors = wordSlab[int]{}
	out.Blocks = nil
	out.Next = ValueID(f.ParamCount())
	blocks := make([]int, n)
	ids := map[ValueID]ValueID{}
	for i := range f.Params() {
		ids[ValueID(i)] = ValueID(i)
	}
	for b, block := range f.Blocks {
		if !live[b] {
			continue
		}
		blocks[b] = len(out.Blocks)
		out.Blocks = append(out.Blocks, Block{})
		for _, in := range block.Instructions {
			if _, exists := ids[in.ID]; exists || in.ID < 0 || in.ID >= f.Next {
				return false
			}
			ids[in.ID] = out.Next
			out.Next++
		}
	}
	for b, block := range f.Blocks {
		if !live[b] {
			continue
		}
		dst := &out.Blocks[blocks[b]]
		for _, src := range block.Instructions {
			in := src
			in.ID = ids[src.ID]
			in.Args = nil
			in.Incoming = nil
			if src.Op == Phi && len(src.Args) != len(src.Incoming) {
				return false
			}
			if src.Op != Phi && len(src.Incoming) != 0 {
				return false
			}
			for j, arg := range src.Args {
				if src.Op == Phi {
					p := src.Incoming[j]
					if p < 0 || p >= n {
						return false
					}
					if !live[p] {
						continue
					}
					in.Incoming = append(in.Incoming, blocks[p])
				}
				v, ok := ids[arg]
				if !ok {
					return false
				}
				in.Args = append(in.Args, v)
			}
			in.Args = out.operands.copy(in.Args)
			in.Incoming = out.predecessors.copy(in.Incoming)
			dst.Instructions = append(dst.Instructions, in)
		}
		dst.End = block.End
		dst.End.Targets = nil
		for _, t := range block.End.Targets {
			dst.End.Targets = append(dst.End.Targets, blocks[t])
		}
		dst.End.Targets = out.predecessors.copy(dst.End.Targets)
		if block.End.Kind != "br" {
			v, ok := ids[block.End.Value]
			if !ok {
				return false
			}
			dst.End.Value = v
		}
	}
	if err := out.VerifyFast(); err != nil {
		return false
	}
	*f = out
	return true
}
