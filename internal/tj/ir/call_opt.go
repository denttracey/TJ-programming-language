package ir

import "strconv"

// CallOptions deliberately separates whole-call constant evaluation, constant
// argument specialization (in-place), and ordinary small-body inlining.
type CallOptions struct{ Constants, Specialize, Inline bool }

func (o CallOptions) Enabled() bool { return o.Constants || o.Specialize || o.Inline }

// ScalarTemplate accepts only verified, nonrecursive, straight-line scalar
// code. Polls from earlier expansions are preserved, never evaluated away.
// Float operations may be copied but never evaluated here.
func ScalarTemplate(f *Function) bool { return scalarTemplateShape(f, false) }

func scalarTemplateShape(f *Function, allowCalls bool) bool {
	if len(f.Blocks) != 1 || !ScalarType(f.Result()) || len(f.Blocks[0].Instructions) > 12 || f.Blocks[0].End.Kind != "ret" {
		return false
	}
	for _, t := range f.Params() {
		if !ScalarType(t) {
			return false
		}
	}
	for _, in := range f.Blocks[0].Instructions {
		switch in.Op {
		case Const, Add, Sub, Mul, Neg, Not, Eq, Ne, Lt, Le, Gt, Ge, Poll:
		case Call:
			if !allowCalls || !ScalarType(in.Type()) {
				return false
			}
		default:
			return false
		}
	}
	return true
}

// ExtendCallTemplates discovers bounded nonrecursive call chains. Each round
// sees only the previous round's proven templates, so a cyclic call graph
// cannot bootstrap itself into the trusted set. Source order is deterministic.
func ExtendCallTemplates(candidates []*Function, opt CallOptions) map[string]*Function {
	templates := map[string]*Function{}
	for _, f := range candidates {
		if ScalarTemplate(f) {
			templates[f.Name] = f
		}
	}
	for round := 0; round < 2; round++ {
		var added []*Function
		for _, f := range candidates {
			if templates[f.Name] == nil && scalarTemplateShape(f, true) {
				optimized := f.OptimizeCalls(templates, opt)
				if ScalarTemplate(optimized) {
					added = append(added, optimized)
				}
			}
		}
		if len(added) == 0 {
			break
		}
		for _, f := range added {
			templates[f.Name] = f
		}
	}
	return templates
}

// Small exact integer arithmetic avoids discrepancies between the bootstrap
// runtime and LLVM overflow semantics. Larger values are left to LLVM.
func foldCallScalar(in Instruction, constants map[ValueID]Instruction) Instruction {
	if in.Op == Const {
		return in
	}
	if len(in.Args) < 1 || len(in.Args) > 2 {
		return in
	}
	a, ok := constants[in.Args[0]]
	if !ok || (a.Type() != Int && a.Type() != Bool) {
		return in
	}
	x, e := strconv.ParseInt(a.Literal, 10, 64)
	if e != nil || x < -1000000 || x > 1000000 {
		return in
	}
	var y int64
	if len(in.Args) == 2 {
		b, ok := constants[in.Args[1]]
		if !ok || b.Type() != a.Type() {
			return in
		}
		y, e = strconv.ParseInt(b.Literal, 10, 64)
		if e != nil || y < -1000000 || y > 1000000 {
			return in
		}
	}
	var n int64
	switch in.Op {
	case Add:
		n = x + y
	case Sub:
		n = x - y
	case Mul:
		n = x * y
	case Neg:
		n = -x
	case Not:
		n = 1 - x
	case Eq:
		if x == y {
			n = 1
		}
	case Ne:
		if x != y {
			n = 1
		}
	case Lt:
		if x < y {
			n = 1
		}
	case Le:
		if x <= y {
			n = 1
		}
	case Gt:
		if x > y {
			n = 1
		}
	case Ge:
		if x >= y {
			n = 1
		}
	default:
		return in
	}
	return Instruction{ID: in.ID, typeRef: standaloneInstructionType(in.Type()), Op: Const, Literal: strconv.FormatInt(n, 10)}
}

// OptimizeCalls constructs a new graph. The original, verified graph is the
// fallback if the new one fails validation. No argument evaluation is removed.
// Every eliminated call retains its post-call poll, including in a scalar caller.
func (f *Function) OptimizeCalls(templates map[string]*Function, opt CallOptions) *Function {
	if !opt.Enabled() || len(templates) == 0 {
		return f
	}
	// Most functions have no eligible direct call. Avoid rebuilding them.
	eligible := false
	for _, b := range f.Blocks {
		for _, in := range b.Instructions {
			if in.Op == Call && templates[in.Literal] != nil && in.Literal != f.Name {
				eligible = true
				break
			}
		}
		if eligible {
			break
		}
	}
	if !eligible {
		return f
	}
	out := *f
	out.types = nil
	out.operands = wordSlab[ValueID]{}
	out.predecessors = wordSlab[int]{}
	out.Blocks = make([]Block, len(f.Blocks))
	constants := map[ValueID]Instruction{}
	aliases := map[ValueID]ValueID{}
	resolve := func(v ValueID) ValueID {
		for {
			n, ok := aliases[v]
			if !ok {
				return v
			}
			v = n
		}
	}
	budget := 48
	changed := false

	for bi, b := range f.Blocks {
		out.Blocks[bi].End = b.End
		for _, original := range b.Instructions {
			in := original
			in.Args = out.operands.copy(in.Args)
			for i, v := range in.Args {
				in.Args[i] = resolve(v)
			}
			if in.Op == Call && budget > 0 {
				callee := templates[in.Literal]
				if callee != nil && callee.Name != f.Name {
					size := len(callee.Blocks[0].Instructions)
					known := 0
					for _, v := range in.Args {
						if _, ok := constants[v]; ok {
							known++
						}
					}
					expand := (opt.Inline && size <= 4) || (opt.Specialize && known > 0)
					evaluate := opt.Constants && known == len(in.Args)
					if size <= budget && (expand || evaluate) {
						mapping := map[ValueID]ValueID{}
						for i, v := range in.Args {
							mapping[ValueID(i)] = v
						}
						local := map[ValueID]Instruction{}
						for _, v := range in.Args {
							if c, ok := constants[v]; ok {
								local[v] = c
							}
						}
						next := out.Next
						var code []Instruction
						for _, src := range callee.Blocks[0].Instructions {
							x := src
							x.ID = next
							next++
							x.Args = make([]ValueID, len(src.Args))
							for j, v := range src.Args {
								x.Args[j] = mapping[v]
							}
							x.Args = out.operands.copy(x.Args)
							mapping[src.ID] = x.ID
							if opt.Constants || opt.Specialize {
								x = foldCallScalar(x, local)
							}
							if x.Op == Const {
								local[x.ID] = x
							}
							code = append(code, x)
						}
						result := mapping[callee.Blocks[0].End.Value]
						c, constant := local[result]
						if evaluate && constant {
							c.ID = in.ID
							// Preserve all transitive polls, even when the result
							// is completely evaluated at compile time.
							polls := make([]Instruction, 0, len(code)+1)
							for _, x := range code {
								if x.Op == Poll {
									polls = append(polls, x)
								}
							}
							code = append(polls, c)
							result = in.ID
							expand = true
						}
						if expand {
							out.Next = next
							budget -= size + 1
							changed = true
							for _, x := range code {
								if x.Op == Const {
									constants[x.ID] = x
								}
							}
							out.Blocks[bi].Instructions = append(out.Blocks[bi].Instructions, code...)
							if result != in.ID {
								aliases[in.ID] = result
							}
							out.Blocks[bi].Instructions = append(out.Blocks[bi].Instructions, Instruction{ID: out.Next, typeRef: standaloneInstructionType(Void), Op: Poll})
							out.Next++
							continue
						}
					}
				}
			}
			if opt.Constants {
				in = foldCallScalar(in, constants)
			}
			if in.Op == Const {
				constants[in.ID] = in
			}
			out.Blocks[bi].Instructions = append(out.Blocks[bi].Instructions, in)
		}
	}
	if !changed {
		return f
	}
	// The verifier requires a dense definition namespace. Renumber all
	// surviving values in deterministic block/instruction order before fixing
	// uses, including backedge phi inputs.
	dense := map[ValueID]ValueID{}
	for i := range f.Params() {
		dense[ValueID(i)] = ValueID(i)
	}
	out.Next = ValueID(f.ParamCount())
	for bi := range out.Blocks {
		for i := range out.Blocks[bi].Instructions {
			in := &out.Blocks[bi].Instructions[i]
			dense[in.ID] = out.Next
			in.ID = out.Next
			out.Next++
		}
	}
	// Phi operands may reference definitions in later-listed blocks.
	for bi := range out.Blocks {
		b := &out.Blocks[bi]
		for i := range b.Instructions {
			for j, v := range b.Instructions[i].Args {
				b.Instructions[i].Args[j] = dense[resolve(v)]
			}
		}
		if b.End.Kind == "ret" || b.End.Kind == "cond" {
			b.End.Value = dense[resolve(b.End.Value)]
		}
	}
	if err := out.VerifyFast(); err != nil {
		return f
	}
	return &out
}
