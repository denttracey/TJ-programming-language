package ir

import "strconv"

// Promote fixed scalar arrays defined in the entry block across CFG joins and
// loops. Every alias must resolve to the original SSA owner; any publication,
// identity observation, managed index/result, resize or call keeps heap ABI.
func (f *Function) PromoteCFGArrays() *Function {
	if len(f.Blocks) > 48 || f.Next > 384 {
		return f
	}
	for i := 0; i < 8; i++ {
		next := f.promoteTracedArray()
		if next == f {
			// Straight-line boxed graphs retain their existing scalar fold.
			// Raw typed arrays can also benefit in a single verified block.
			next = f.promoteOneCFGArray(len(f.Blocks) < 2)
		}
		if next == f {
			break
		}
		f = next
	}
	return f
}
func (f *Function) promoteOneCFGArray(rawOnly bool) *Function {
	var candidates []Instruction
	for _, in := range f.Blocks[0].Instructions {
		if in.Op == ArrayNew && (!rawOnly || in.Literal == "raw") && StackArrayType(ArrayElem(in.Type()), len(in.Args)) != "" {
			candidates = append(candidates, in)
		}
	}
	if len(candidates) == 0 {
		return f
	}
	defs := map[ValueID]Instruction{}
	for _, b := range f.Blocks {
		for _, in := range b.Instructions {
			defs[in.ID] = in
		}
	}
	for _, obj := range candidates {
		boxes := map[ValueID]bool{}
		ok := true
		add := func(v ValueID) {
			if defs[v].Op != Box {
				ok = false
			} else {
				boxes[v] = true
			}
		}
		if obj.Literal != "raw" {
			for _, a := range obj.Args {
				add(a)
			}
		}
		for _, b := range f.Blocks {
			if b.End.Kind != "br" && b.End.Value == obj.ID {
				ok = false
			}
			for _, in := range b.Instructions {
				for j, a := range in.Args {
					if a == obj.ID && !(j == 0 && (in.Op == Root || in.Op == ArrayRead || in.Op == ArrayWrite)) {
						ok = false
					}
				}
				if (in.Op == ArrayRead || in.Op == ArrayWrite) && in.Args[0] == obj.ID {
					if in.Literal != "raw" {
						if rawOnly {
							ok = false
						}
						for _, a := range in.Args[1:] {
							add(a)
						}
					}
				}
			}
		}
		if !ok {
			continue
		}
		for _, b := range f.Blocks {
			if b.End.Kind != "br" {
				delete(boxes, b.End.Value)
			}
			for _, in := range b.Instructions {
				for j, a := range in.Args {
					if !(in.Op == Root || in.ID == obj.ID || ((in.Op == ArrayRead || in.Op == ArrayWrite) && j > 0 && in.Args[0] == obj.ID)) {
						delete(boxes, a)
					}
				}
			}
		}
		out := *f
		out.types = nil
		out.operands = wordSlab[ValueID]{}
		out.predecessors = wordSlab[int]{}
		out.Blocks = make([]Block, len(f.Blocks))
		for bi, b := range f.Blocks {
			out.Blocks[bi].End = b.End
			for _, in := range b.Instructions {
				switch {
				case in.ID == obj.ID:
					in.Op = StackArrayNew
					in.typeRef = out.instructionType(StackArrayType(ArrayElem(obj.Type()), len(obj.Args)))
					args := make([]ValueID, 0, len(obj.Args))
					for _, a := range obj.Args {
						if obj.Literal != "raw" {
							a = defs[a].Args[0]
						}
						args = append(args, a)
					}
					in.Literal = ""
					in.Args = out.operands.copy(args)
				case boxes[in.ID], in.Op == Root && (in.Args[0] == obj.ID || boxes[in.Args[0]]):
					in = Instruction{ID: in.ID, typeRef: standaloneInstructionType(Void), Op: Poll}
				case (in.Op == ArrayRead || in.Op == ArrayWrite) && in.Args[0] == obj.ID:
					op := StackArrayRead
					if in.Op == ArrayWrite {
						op = StackArrayWrite
					}
					args := []ValueID{obj.ID}
					for _, a := range in.Args[1:] {
						if in.Literal != "raw" {
							a = defs[a].Args[0]
						}
						args = append(args, a)
					}
					in.Op = op
					in.Literal = ""
					in.Args = out.operands.copy(args)
				}
				out.Blocks[bi].Instructions = append(out.Blocks[bi].Instructions, in)
				if in.Op == StackArrayRead || in.Op == StackArrayWrite || in.Op == StackArrayNew {
					out.Emit(bi, Void, Poll, "")
				}
			}
		}
		if err := out.VerifyFast(); err == nil {
			return &out
		}
	}
	return f
}

// PromoteExtendedArrays applies bounded non-escape proofs in extended graphs.
// Raw scalar arrays use entry stack slots; managed arrays use traced slots.
// No alias escape, identity observation, resize or dynamic-call use is
// admitted by the raw scalar proof. Collector policy is unchanged.
func (f *Function) PromoteExtendedArrays() *Function {
	if len(f.Blocks) > 48 || f.Next > 384 {
		return f
	}
	for i := 0; i < 8; i++ {
		next := f.promoteTracedArray()
		if next == f {
			next = f.promoteOneCFGArray(true)
		}
		if next == f {
			break
		}
		f = next
	}
	return f
}

// Split bounded, private managed arrays into typed shadow-frame slots. Only
// statically in-range indices are accepted; dynamic indices and publication
// retain heap semantics. Every managed load retains its original root.
func (f *Function) promoteTracedArray() *Function {
	var candidates []Instruction
	for _, b := range f.Blocks {
		for _, in := range b.Instructions {
			if in.Op == ArrayNew && RootSlotType(ArrayElem(in.Type())) != "" && len(in.Args) > 0 && len(in.Args) <= 32 {
				candidates = append(candidates, in)
			}
		}
	}
	if len(candidates) == 0 {
		return f
	}
	defs := make(map[ValueID]Instruction)
	for _, b := range f.Blocks {
		for _, in := range b.Instructions {
			defs[in.ID] = in
		}
	}
	for _, obj := range candidates {
		elem := ArrayElem(obj.Type())
		if obj.Op != ArrayNew || RootSlotType(elem) == "" || len(obj.Args) == 0 || len(obj.Args) > 32 {
			continue
		}
		index := func(v ValueID) int {
			c := defs[v]
			if c.Op == Box {
				c = defs[c.Args[0]]
			}
			if c.Op != Const || c.Type() != Int {
				return -1
			}
			n, e := strconv.Atoi(c.Literal)
			if e != nil || n < 0 || n >= len(obj.Args) {
				return -1
			}
			return n
		}
		ok := true
		for _, b := range f.Blocks {
			if b.End.Kind != "br" && b.End.Value == obj.ID {
				ok = false
			}
			for _, in := range b.Instructions {
				for j, a := range in.Args {
					if a == obj.ID && !(j == 0 && (in.Op == Root || in.Op == ArrayRead || in.Op == ArrayWrite)) {
						ok = false
					}
				}
				if (in.Op == ArrayRead || in.Op == ArrayWrite) && in.Args[0] == obj.ID && index(in.Args[1]) < 0 {
					ok = false
				}
			}
		}
		if !ok {
			continue
		}
		out := *f
		out.types = nil
		out.operands = wordSlab[ValueID]{}
		out.predecessors = wordSlab[int]{}
		out.Blocks = make([]Block, len(f.Blocks))
		prefix := 0
		for _, t := range f.Params() {
			if ManagedType(t) {
				prefix++
			}
		}
		out.Blocks[0].Instructions = append(out.Blocks[0].Instructions, f.Blocks[0].Instructions[:prefix]...)
		slots := make([]ValueID, len(obj.Args))
		for i := range slots {
			slots[i] = out.Emit(0, RootSlotType(elem), RootSlot, "")
		}
		for bi, b := range f.Blocks {
			out.Blocks[bi].End = b.End
			start := 0
			if bi == 0 {
				start = prefix
			}
			for _, in := range b.Instructions[start:] {
				switch {
				case in.ID == obj.ID:
					for i, v := range in.Args {
						out.Emit(bi, Void, RootStore, "", slots[i], v)
					}
					in = Instruction{ID: in.ID, typeRef: standaloneInstructionType(Void), Op: Poll}
				case in.Op == Root && in.Args[0] == obj.ID:
					in = Instruction{ID: in.ID, typeRef: standaloneInstructionType(Void), Op: Poll}
				case in.Op == ArrayRead && in.Args[0] == obj.ID:
					in.Op = RootLoad
					in.Literal = ""
					in.Args = out.operands.copy([]ValueID{slots[index(in.Args[1])]})
				case in.Op == ArrayWrite && in.Args[0] == obj.ID:
					out.Emit(bi, Void, RootStore, "", slots[index(in.Args[1])], in.Args[2])
					in = Instruction{ID: in.ID, typeRef: standaloneInstructionType(Void), Op: Poll}
				}
				out.Blocks[bi].Instructions = append(out.Blocks[bi].Instructions, in)
			}
		}
		if err := out.VerifyFast(); err == nil {
			return &out
		}
	}
	return f
}
