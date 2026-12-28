package ir

// ConditionalConstants propagates the three-point SSA lattice over executable
// CFG edges. Unknown values start at bottom; parameters and unsupported
// instructions are overdefined. The bounded solver never rewrites on timeout.
// It deliberately leaves phi instructions in place (LLVM requires phis first).
func (f *Function) ConditionalConstants() *Function {
	n := len(f.Blocks)
	if n < 2 || n > 48 || f.Next > 384 {
		return f
	}
	hasConst := false
	hasCond := false
	for _, b := range f.Blocks {
		if b.End.Kind == "cond" {
			hasCond = true
		}
		for _, in := range b.Instructions {
			if in.Op == Const && (in.Type() == Int || in.Type() == Bool) {
				hasConst = true
			}
		}
	}
	if !hasConst || !hasCond {
		return f
	}
	states := make([]int, f.Next) // 0 bottom, 1 constant, 2 overdefined
	constants := map[ValueID]Instruction{}
	for i := range f.Params() {
		states[i] = 2
	}
	edges := make([][]bool, n)
	live := make([]bool, n)
	live[0] = true
	for i := range edges {
		edges[i] = make([]bool, n)
	}
	// A value change revisits only blocks that consume it. New executable
	// edges revisit the destination (including phi nodes). Queue membership
	// is deduplicated; unreachable users are handled when their edge arrives.
	users := make([][]int, f.Next)
	for bi, b := range f.Blocks {
		for _, in := range b.Instructions {
			for _, a := range in.Args {
				users[a] = append(users[a], bi)
			}
		}
		if b.End.Kind == "cond" {
			users[b.End.Value] = append(users[b.End.Value], bi)
		}
	}
	queue := []int{0}
	pending := make([]bool, n)
	pending[0] = true
	enqueue := func(b int) {
		if live[b] && !pending[b] {
			queue = append(queue, b)
			pending[b] = true
		}
	}
	steps := 0
	for len(queue) > 0 {
		if steps >= 4096 {
			return f
		}
		steps++
		bi := queue[0]
		queue = queue[1:]
		pending[bi] = false
		b := f.Blocks[bi]
		for _, in := range b.Instructions {
			if states[in.ID] == 2 {
				continue
			}
			state := 2
			value := in
			switch in.Op {
			case Const:
				state = 1
			case Phi:
				state = 0
				for j, p := range in.Incoming {
					if !edges[p][bi] {
						continue
					}
					a := in.Args[j]
					s := states[a]
					if s == 0 {
						continue
					}
					if s == 2 {
						state = 2
						break
					}
					c := constants[a]
					if state == 1 && (value.Type() != c.Type() || value.Literal != c.Literal) {
						state = 2
						break
					}
					state = 1
					value = c
				}
			case Add, Sub, Mul, Neg, Not, Eq, Ne, Lt, Le, Gt, Ge:
				state = 1
				for _, a := range in.Args {
					if states[a] == 2 {
						state = 2
						break
					}
					if states[a] == 0 {
						state = 0
					}
				}
				if state == 1 {
					value = foldCallScalar(in, constants)
					if value.Op != Const {
						state = 2
					}
				}
			}
			if state == 0 {
				continue
			}
			old := states[in.ID]
			if old == 1 && state == 1 {
				c := constants[in.ID]
				if c.Type() != value.Type() || c.Literal != value.Literal {
					state = 2
				}
			}
			if old != state {
				states[in.ID] = state
				for _, user := range users[in.ID] {
					enqueue(user)
				}
				if state == 1 {
					constants[in.ID] = value
				} else {
					delete(constants, in.ID)
				}
			}
		}
		targets := b.End.Targets
		if b.End.Kind == "cond" {
			s := states[b.End.Value]
			if s == 0 {
				continue
			}
			if s == 1 {
				if constants[b.End.Value].Literal == "1" {
					targets = targets[:1]
				} else {
					targets = targets[1:]
				}
			}
		}
		for _, t := range targets {
			if !edges[bi][t] {
				edges[bi][t] = true
				live[t] = true
				enqueue(t)
			}
		}
	}
	// If an executable branch is still bottom, we cannot safely prune it.
	for bi, b := range f.Blocks {
		if live[bi] && b.End.Kind == "cond" && states[b.End.Value] == 0 {
			return f
		}
	}
	changed := false
	for bi, b := range f.Blocks {
		if !live[bi] || b.End.Kind == "cond" && states[b.End.Value] == 1 {
			changed = true
			break
		}
	}
	if !changed {
		return f
	}
	out := *f
	out.types = nil
	out.operands = wordSlab[ValueID]{}
	out.predecessors = wordSlab[int]{}
	out.Blocks = nil
	blocks := make([]int, n)
	ids := map[ValueID]ValueID{}
	for i := range f.Params() {
		ids[ValueID(i)] = ValueID(i)
	}
	out.Next = ValueID(f.ParamCount())
	for bi, b := range f.Blocks {
		if !live[bi] {
			continue
		}
		blocks[bi] = len(out.Blocks)
		out.Blocks = append(out.Blocks, Block{})
		for _, in := range b.Instructions {
			ids[in.ID] = out.Next
			out.Next++
		}
	}
	for bi, b := range f.Blocks {
		if !live[bi] {
			continue
		}
		dst := &out.Blocks[blocks[bi]]
		for _, src := range b.Instructions {
			in := src
			in.ID = ids[src.ID]
			in.Args = nil
			in.Incoming = nil
			if src.Op != Phi && states[src.ID] == 1 && src.Op != Const {
				c := constants[src.ID]
				in.Op = Const
				in.Literal = c.Literal
			} else {
				for j, a := range src.Args {
					if src.Op == Phi {
						p := src.Incoming[j]
						if !edges[p][bi] {
							continue
						}
						in.Incoming = append(in.Incoming, blocks[p])
					}
					v, ok := ids[a]
					if !ok {
						return f
					}
					in.Args = append(in.Args, v)
				}
			}
			in.Args = out.operands.copy(in.Args)
			in.Incoming = out.predecessors.copy(in.Incoming)
			dst.Instructions = append(dst.Instructions, in)
		}
		dst.End = b.End
		dst.End.Targets = nil
		if b.End.Kind == "cond" && states[b.End.Value] == 1 {
			dst.End.Kind = "br"
			dst.End.Value = 0
		} else if b.End.Kind == "ret" || b.End.Kind == "cond" {
			dst.End.Value = ids[b.End.Value]
		}
		for _, t := range b.End.Targets {
			if edges[bi][t] {
				dst.End.Targets = append(dst.End.Targets, blocks[t])
			}
		}
		dst.End.Targets = out.predecessors.copy(dst.End.Targets)
	}
	if err := out.VerifyFast(); err != nil {
		return f
	}
	return &out
}

// FlattenLinearCFG removes trivial unconditional CFG edges on a single
// acyclic path, resolving single-predecessor phis. This exposes private arrays
// to the existing scalar replacement pass without changing evaluation order.
func (f *Function) FlattenLinearCFG() *Function {
	if len(f.Blocks) < 2 {
		return f
	}
	for _, b := range f.Blocks {
		if b.End.Kind == "cond" {
			return f
		}
	}
	seen := map[int]bool{}
	ids := map[ValueID]ValueID{}
	out := f.newSameSignature()
	out.Signatures = f.Signatures
	out.Objects = f.Objects
	for i := range f.Params() {
		ids[ValueID(i)] = ValueID(i)
	}
	bi := 0
	prev := -1
	for {
		if seen[bi] {
			return f
		}
		seen[bi] = true
		b := f.Blocks[bi]
		for _, in := range b.Instructions {
			if in.Op == Phi {
				if len(in.Args) != 1 || in.Incoming[0] != prev {
					return f
				}
				v, ok := ids[in.Args[0]]
				if !ok {
					return f
				}
				ids[in.ID] = v
				continue
			}
			args := make([]ValueID, len(in.Args))
			for i, a := range in.Args {
				v, ok := ids[a]
				if !ok {
					return f
				}
				args[i] = v
			}
			ids[in.ID] = out.Emit(0, in.Type(), in.Op, in.Literal, args...)
		}
		if b.End.Kind == "ret" {
			if len(seen) != len(f.Blocks) {
				return f
			}
			v, ok := ids[b.End.Value]
			if !ok {
				return f
			}
			out.Blocks[0].End = Terminator{Kind: "ret", Value: v}
			break
		}
		if b.End.Kind != "br" {
			return f
		}
		prev = bi
		bi = b.End.Targets[0]
	}
	if err := out.VerifyFast(); err != nil {
		return f
	}
	return out
}
