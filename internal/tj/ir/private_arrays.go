package ir

import "strconv"

// FoldPrivateArrays performs a deliberately narrow typed scalar replacement.
// A straight-line scalar-only function can replace local array literals and
// in-range constant reads with their scalar operands. Any managed argument,
// returned reference, dynamic index, mutation, or unsupported use abandons
// the rewrite. The original graph is never modified.
func (f *Function) FoldPrivateArrays() *Function {
	if len(f.Blocks) != 1 || !ScalarType(f.Result()) {
		return f
	}
	for _, t := range f.Params() {
		if !ScalarType(t) {
			return f
		}
	}
	if !f.HasManagedRoots() {
		return f
	}
	if err := f.VerifyFast(); err != nil {
		return f
	}
	out := f.newSameSignature()
	out.Signatures = f.Signatures
	out.Objects = f.Objects
	values := map[ValueID]ValueID{}
	boxes := map[ValueID]ValueID{}
	arrays := map[ValueID][]ValueID{}
	constants := map[ValueID]int64{}
	for i := range f.Params() {
		values[ValueID(i)] = ValueID(i)
	}
	folded := false
	for _, in := range f.Blocks[0].Instructions {
		switch in.Op {
		case Root:
			if _, ok := boxes[in.Args[0]]; !ok {
				if _, ok := arrays[in.Args[0]]; !ok {
					return f
				}
			}
		case Box:
			v, ok := values[in.Args[0]]
			if !ok {
				return f
			}
			boxes[in.ID] = v
		case ArrayNew:
			vs := make([]ValueID, len(in.Args))
			for i, a := range in.Args {
				v, ok := boxes[a]
				if !ok {
					return f
				}
				vs[i] = v
			}
			arrays[in.ID] = vs
		case ArrayRead:
			vs, ok := arrays[in.Args[0]]
			if !ok {
				return f
			}
			index, ok := boxes[in.Args[1]]
			if !ok {
				return f
			}
			n, ok := constants[index]
			if !ok || n < 0 || n >= int64(len(vs)) {
				return f
			}
			values[in.ID] = vs[n]
			folded = true
		default:
			if ManagedType(in.Type()) || in.Op == Phi {
				return f
			}
			args := make([]ValueID, len(in.Args))
			for i, a := range in.Args {
				v, ok := values[a]
				if !ok {
					return f
				}
				args[i] = v
			}
			id := out.Emit(0, in.Type(), in.Op, in.Literal, args...)
			values[in.ID] = id
			if in.Op == Const && in.Type() == Int {
				if n, e := strconv.ParseInt(in.Literal, 10, 64); e == nil {
					constants[id] = n
				}
			}
		}
	}
	if !folded || f.Blocks[0].End.Kind != "ret" {
		return f
	}
	result, ok := values[f.Blocks[0].End.Value]
	if !ok {
		return f
	}
	out.Blocks[0].End = Terminator{Kind: "ret", Value: result}
	if err := out.VerifyFast(); err != nil {
		return f
	}
	return out
}
