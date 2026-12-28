package ir

// InlineCandidate is distinct from constant evaluation eligibility. Calls and
// division helpers are copied in their original order, never executed here.
func InlineCandidate(f *Function) bool {
	if len(f.Blocks) < 1 || len(f.Blocks) > 8 || f.Next > 48 || !ScalarType(f.Result()) {
		return false
	}
	for _, t := range f.Params() {
		if !ScalarType(t) {
			return false
		}
	}
	if ScalarTemplate(f) {
		return false
	}
	for i, b := range f.Blocks {
		for _, t := range b.End.Targets {
			if t <= i {
				return false
			}
		}
		for _, in := range b.Instructions {
			switch in.Op {
			case Const, Add, Sub, Mul, Div, Rem, Neg, Not, Eq, Ne, Lt, Le, Gt, Ge, Phi, Poll:
			case Call:
				sig, ok := f.Signatures[in.Literal]
				if !ok || !ScalarType(sig.Result()) {
					return false
				}
				for _, t := range sig.Params() {
					if !ScalarType(t) {
						return false
					}
				}
			default:
				return false
			}
		}
	}
	return true
}

// InlineCFG copies a bounded, forward-edge scalar callee into a caller. Each
// return feeds a phi in a continuation block, followed by the original call's
// safepoint. Existing outgoing phi edges are redirected to the continuation.
// Scalar-only bodies may retain calls (including recursive calls) and safe
// division/remainder helpers. No managed frame or private storage is copied.
func inlineCFGAt(f, callee *Function, bi, ii int) *Function {
	call := f.Blocks[bi].Instructions[ii]
	if !InlineCandidate(callee) || call.Op != Call || len(call.Args) != callee.ParamCount() {
		return f
	}
	out := *f
	out.types = nil
	out.operands = wordSlab[ValueID]{}
	out.predecessors = wordSlab[int]{}
	out.Blocks = make([]Block, len(f.Blocks)+len(callee.Blocks)+1)
	base := len(f.Blocks)
	join := base + len(callee.Blocks)
	for i, b := range f.Blocks {
		out.Blocks[i].End = b.End
		for _, src := range b.Instructions {
			in := src
			in.Args = out.operands.copy(src.Args)
			in.Incoming = out.predecessors.copy(src.Incoming)
			for j, p := range in.Incoming {
				if p == bi {
					in.Incoming[j] = join
				}
			}
			out.Blocks[i].Instructions = append(out.Blocks[i].Instructions, in)
		}
	}
	old := out.Blocks[bi]
	out.Blocks[bi].Instructions = old.Instructions[:ii]
	out.Blocks[bi].End = Terminator{Kind: "br", Targets: out.predecessors.copy([]int{base})}
	out.Blocks[join].End = old.End
	ids := map[ValueID]ValueID{}
	for i, a := range call.Args {
		ids[ValueID(i)] = a
	}
	for _, b := range callee.Blocks {
		for _, in := range b.Instructions {
			ids[in.ID] = out.Next
			out.Next++
		}
	}
	var args []ValueID
	var pred []int
	for i, b := range callee.Blocks {
		dst := &out.Blocks[base+i]
		for _, src := range b.Instructions {
			in := src
			in.ID = ids[src.ID]
			in.Args = nil
			in.Incoming = nil
			for _, a := range src.Args {
				in.Args = append(in.Args, ids[a])
			}
			for _, p := range src.Incoming {
				in.Incoming = append(in.Incoming, base+p)
			}
			in.Args = out.operands.copy(in.Args)
			in.Incoming = out.predecessors.copy(in.Incoming)
			dst.Instructions = append(dst.Instructions, in)
		}
		if b.End.Kind == "ret" {
			args = append(args, ids[b.End.Value])
			pred = append(pred, base+i)
			dst.End = Terminator{Kind: "br", Targets: out.predecessors.copy([]int{join})}
		} else {
			dst.End = b.End
			dst.End.Value = ids[b.End.Value]
			dst.End.Targets = nil
			for _, t := range b.End.Targets {
				dst.End.Targets = append(dst.End.Targets, base+t)
			}
			dst.End.Targets = out.predecessors.copy(dst.End.Targets)
		}
	}
	out.Blocks[join].Instructions = append([]Instruction{{ID: call.ID, typeRef: standaloneInstructionType(call.Type()), Op: Phi, Args: out.operands.copy(args), Incoming: out.predecessors.copy(pred)}, {ID: out.Next, typeRef: standaloneInstructionType(Void), Op: Poll}}, old.Instructions[ii+1:]...)
	out.Next++
	if err := out.VerifyFast(); err != nil {
		return f
	}
	return &out
}

// Adaptive expansion budget decreases as the caller grows, preventing code
// size blowups. Specialization runs first so reusable constant variants are
// kept out of line rather than copied at every caller.
func (p *ClonePlan) InlineCFG(f *Function, constantsOnly bool) *Function {
	candidates := p.InlineCandidates
	if constantsOnly {
		candidates = p.Candidates
	}
	if len(candidates) == 0 || len(f.Blocks) > 16 || f.Next > 192 {
		return f
	}
	budget := 48 - int(f.Next)/4
	if budget < 8 {
		return f
	}
	out := f
	expanded := map[string]bool{}
	for attempt := 0; attempt < 3; attempt++ {
		changed := false
		constants := map[ValueID]bool{}
		if constantsOnly {
			for _, b := range out.Blocks {
				for _, in := range b.Instructions {
					if in.Op == Const {
						constants[in.ID] = true
					}
				}
			}
		}
	scan:
		for bi, b := range out.Blocks {
			for ii, in := range b.Instructions {
				if in.Op != Call {
					continue
				}
				if constantsOnly {
					all := true
					for _, a := range in.Args {
						if !constants[a] {
							all = false
							break
						}
					}
					if !all {
						continue
					}
				}
				callee := candidates[in.Literal]
				if callee == nil || (constantsOnly && callee.Name == out.Name) || (!CloneCandidate(callee) && expanded[callee.Name]) {
					continue
				}
				cost := int(callee.Next) - callee.ParamCount() + 2*len(callee.Blocks) + 2
				if cost > budget || len(out.Blocks)+len(callee.Blocks)+1 > 32 {
					continue
				}
				next := inlineCFGAt(out, callee, bi, ii)
				if next == out {
					continue
				}
				out = next
				expanded[callee.Name] = true
				budget -= cost
				changed = true
				break scan
			}
		}
		if !changed {
			break
		}
	}
	return out
}
