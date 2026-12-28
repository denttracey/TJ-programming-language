package ir

import "strconv"

// PathConstants propagates exact SSA facts through forward CFG edges. At joins
// only facts shared by every incoming edge survive. No floating-point identity,
// trapping operation, memory access, or poll is removed. Cyclic graphs retain
// the original graph (SCCP still handles them).
func (f *Function) PathConstants() *Function {
	n := len(f.Blocks)
	if n < 2 || n > 32 || f.Next > 192 {
		return f
	}
	conditions := 0
	interesting := false
	forward := true
	for bi, b := range f.Blocks {
		if b.End.Kind == "cond" {
			conditions++
		}
		for _, t := range b.End.Targets {
			if t <= bi {
				forward = false
			}
		}
		for _, in := range b.Instructions {
			if in.Op == Eq || in.Op == Ne || in.Op == Sub && len(in.Args) == 2 && in.Args[0] == in.Args[1] {
				interesting = true
			}
		}
	}
	if conditions == 0 || (conditions == 1 && !interesting) {
		return f
	}
	order := make([]int, 0, n)
	if forward {
		for i := 0; i < n; i++ {
			order = append(order, i)
		}
	} else {
		indegree := make([]int, n)
		for _, b := range f.Blocks {
			for _, t := range b.End.Targets {
				indegree[t]++
			}
		}
		for i, d := range indegree {
			if d == 0 {
				order = append(order, i)
			}
		}
		for i := 0; i < len(order); i++ {
			for _, t := range f.Blocks[order[i]].End.Targets {
				indegree[t]--
				if indegree[t] == 0 {
					order = append(order, t)
				}
			}
		}
		if len(order) != n {
			return f
		}
	}
	defs := make([]Instruction, f.Next)
	for i, t := range f.Params() {
		defs[i] = Instruction{ID: ValueID(i), typeRef: standaloneInstructionType(t)}
	}
	for _, b := range f.Blocks {
		for _, in := range b.Instructions {
			defs[in.ID] = in
		}
	}
	facts := make([]map[ValueID]Instruction, n)
	facts[0] = map[ValueID]Instruction{}
	out := *f
	out.types = nil
	out.operands = wordSlab[ValueID]{}
	out.predecessors = wordSlab[int]{}
	out.Blocks = make([]Block, n)
	changed := false
	for _, bi := range order {
		b := f.Blocks[bi]
		local := facts[bi]
		if local == nil {
			return f
		}
		dst := &out.Blocks[bi]
		dst.End = b.End
		for _, src := range b.Instructions {
			in := src
			if in.Op != Phi && (in.Type() == Int || in.Type() == Bool) {
				in = foldCallScalar(in, local)
				if IsCompare(in.Op) && conditions > 1 {
					in = pathCompareConstant(in, defs, local)
				}
				if len(in.Args) == 2 {
					a, c := in.Args[0], in.Args[1]
					t := defs[a].Type()
					if (t == Int || t == Bool) && a == c {
						lit := ""
						switch in.Op {
						case Sub, Ne, Lt, Gt:
							lit = "0"
						case Eq, Le, Ge:
							lit = "1"
						}
						if lit != "" {
							in = Instruction{ID: in.ID, typeRef: standaloneInstructionType(in.Type()), Op: Const, Literal: lit}
						}
					}
					if in.Op == Mul && t == Int && (local[a].Literal == "0" || local[c].Literal == "0") {
						in = Instruction{ID: in.ID, typeRef: standaloneInstructionType(Int), Op: Const, Literal: "0"}
					}
				}
			}
			if in.Op == Const && (in.Type() == Int || in.Type() == Bool) {
				local[in.ID] = in
				if src.Op != Const {
					changed = true
				}
			}
			dst.Instructions = append(dst.Instructions, in)
		}
		if b.End.Kind == "cond" {
			if v, ok := local[b.End.Value]; ok && v.Type() == Bool && defs[b.End.Value].Op != Const {
				id := out.Next
				out.Next++
				dst.Instructions = append(dst.Instructions, Instruction{ID: id, typeRef: standaloneInstructionType(Bool), Op: Const, Literal: v.Literal})
				dst.End.Value = id
				changed = true
			}
		}
		for i, t := range b.End.Targets {
			edge := make(map[ValueID]Instruction, len(local)+2)
			for k, v := range local {
				edge[k] = v
			}
			if b.End.Kind == "cond" && len(b.End.Targets) == 2 && b.End.Targets[0] != b.End.Targets[1] {
				v := b.End.Value
				lit := "0"
				if i == 0 {
					lit = "1"
				}
				edge[v] = Instruction{ID: v, typeRef: standaloneInstructionType(Bool), Op: Const, Literal: lit}
				d := defs[v]
				if len(d.Args) == 2 && ((d.Op == Eq && i == 0) || (d.Op == Ne && i == 1)) {
					a, c := d.Args[0], d.Args[1]
					if x, ok := local[a]; ok && (defs[c].Type() == Int || defs[c].Type() == Bool) {
						x.ID = c
						edge[c] = x
					} else if x, ok := local[c]; ok && (defs[a].Type() == Int || defs[a].Type() == Bool) {
						x.ID = a
						edge[a] = x
					}
				}
			}
			if facts[t] == nil {
				facts[t] = edge
			} else {
				for k, v := range facts[t] {
					x, ok := edge[k]
					if !ok || x.Type() != v.Type() || x.Literal != v.Literal {
						delete(facts[t], k)
					}
				}
			}
		}
	}
	if changed {
		if err := out.VerifyFast(); err == nil {
			return &out
		}
	}
	return f
}

// Normalize a comparison to a nonconstant signed integer SSA value and a
// bounded exact integer constant. Different literal SSA IDs can then match.
func pathIntComparison(in Instruction, defs []Instruction, local map[ValueID]Instruction) (ValueID, Op, int64, bool) {
	if !IsCompare(in.Op) || len(in.Args) != 2 {
		return 0, 0, 0, false
	}
	a, b := in.Args[0], in.Args[1]
	if defs[a].Type() != Int || defs[b].Type() != Int {
		return 0, 0, 0, false
	}
	ca, oka := local[a]
	cb, okb := local[b]
	if !oka && defs[a].Op == Const {
		ca, oka = defs[a], true
	}
	if !okb && defs[b].Op == Const {
		cb, okb = defs[b], true
	}
	if oka == okb {
		return 0, 0, 0, false
	}
	op := in.Op
	v := a
	c := cb
	if oka {
		v = b
		c = ca
		switch op {
		case Lt:
			op = Gt
		case Le:
			op = Ge
		case Gt:
			op = Lt
		case Ge:
			op = Le
		}
	}
	n, e := strconv.ParseInt(c.Literal, 10, 64)
	if e != nil || n < -1000000 || n > 1000000 {
		return 0, 0, 0, false
	}
	return v, op, n, true
}
func pathCompareImplication(known Op, k int64, truth bool, want Op, w int64) (bool, bool) {
	if !truth {
		switch known {
		case Eq:
			known = Ne
		case Ne:
			known = Eq
		case Lt:
			known = Ge
		case Le:
			known = Gt
		case Gt:
			known = Le
		case Ge:
			known = Lt
		}
	}
	lo, hi := int64(0), int64(0)
	hasLo, hasHi := false, false
	switch known {
	case Eq:
		lo, hi, hasLo, hasHi = k, k, true, true
	case Ne:
		if w == k {
			if want == Eq {
				return false, true
			}
			if want == Ne {
				return true, true
			}
		}
		return false, false
	case Lt:
		hi, hasHi = k-1, true
	case Le:
		hi, hasHi = k, true
	case Gt:
		lo, hasLo = k+1, true
	case Ge:
		lo, hasLo = k, true
	}
	switch want {
	case Eq, Ne:
		if (hasLo && lo > w) || (hasHi && hi < w) {
			return want == Ne, true
		}
		if hasLo && hasHi && lo == w && hi == w {
			return want == Eq, true
		}
	case Lt:
		if hasHi && hi < w {
			return true, true
		}
		if hasLo && lo >= w {
			return false, true
		}
	case Le:
		if hasHi && hi <= w {
			return true, true
		}
		if hasLo && lo > w {
			return false, true
		}
	case Gt:
		if hasLo && lo > w {
			return true, true
		}
		if hasHi && hi <= w {
			return false, true
		}
	case Ge:
		if hasLo && lo >= w {
			return true, true
		}
		if hasHi && hi < w {
			return false, true
		}
	}
	return false, false
}
func pathCompareConstant(in Instruction, defs []Instruction, local map[ValueID]Instruction) Instruction {
	v, op, w, ok := pathIntComparison(in, defs, local)
	if !ok {
		return in
	}
	best := ValueID(len(defs))
	lit := ""
	for id, c := range local {
		if id >= best || id == in.ID || c.Type() != Bool {
			continue
		}
		x, kop, k, valid := pathIntComparison(defs[id], defs, local)
		if !valid || x != v {
			continue
		}
		if val, known := pathCompareImplication(kop, k, c.Literal == "1", op, w); known {
			best = id
			lit = "0"
			if val {
				lit = "1"
			}
		}
	}
	if lit != "" {
		return Instruction{ID: in.ID, typeRef: standaloneInstructionType(Bool), Op: Const, Literal: lit}
	}
	return in
}
