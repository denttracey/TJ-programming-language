package ir

// Promote independent structs to typed frame fields. Only direct field uses
// and the defining root are allowed. The owner address never exists at runtime.
// Managed fields use mutable, GC-scanned root slots; scalar fields use allocas.
// Extended graphs admit only typed constructors with no escaping uses;
// unread/unwritten managed fields need neither storage nor a root slot.
// Existing error edges remain intact. Each attempt is transactional,
// retains safepoints and verifies the result.
func (f *Function) PromotePrivateFields() *Function {
	if f.Next > 384 || len(f.Blocks) > 48 {
		return f
	}
	// Bound work even on large compilations with many object candidates.
	for i := 0; i < 8; i++ {
		next := f.promoteOne()
		if next == f {
			break
		}
		f = next
	}
	return f
}
func (f *Function) promoteOne() *Function {
	extended := f.ExtendedGraph()
	var candidates []Instruction
	for _, b := range f.Blocks {
		for _, in := range b.Instructions {
			if (in.Op == ObjectNew || in.Op == ScalarObjectNew) && len(in.Args) > 0 && len(in.Args) <= 16 {
				candidates = append(candidates, in)
			}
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
		fields := f.Objects[obj.Type()].Fields
		if len(fields) != len(obj.Args) {
			continue
		}
		ok := true
		boxes := map[ValueID]bool{}
		for i, field := range fields {
			if extended && (obj.Op != ScalarObjectNew || (ScalarType(field.Type) && Accessor(field.Type) == "")) {
				ok = false
				break
			}
			if ScalarType(field.Type) {
				if obj.Op == ScalarObjectNew {
					continue
				}
				v := defs[obj.Args[i]]
				if v.Op != Box {
					ok = false
					break
				}
				boxes[v.ID] = true
			} else if RootSlotType(field.Type) == "" {
				ok = false
				break
			}
		}
		if !ok {
			continue
		}
		// Distinct terminal regions cannot execute on the same path. Each
		// materializes a fresh SSA definition of the same virtual identity.
		allocBlock := -1
		escapes := make([]int, len(f.Blocks))
		for i := range escapes {
			escapes[i] = -1
		}
		for bi, b := range f.Blocks {
			for ii, in := range b.Instructions {
				if in.ID == obj.ID {
					allocBlock = bi
				}
				if extended && (in.Op == FieldRead || in.Op == FieldWrite || in.Op == ScalarFieldWrite) &&
					in.Args[0] == obj.ID && ManagedType(f.FieldType(obj.Type(), in.Literal)) {
					ok = false
				}
				for j, a := range in.Args {
					if a == obj.ID && !(j == 0 && (in.Op == Root || in.Op == FieldRead || in.Op == FieldWrite || in.Op == ScalarFieldWrite)) && escapes[bi] < 0 {
						escapes[bi] = ii
					}
				}
			}
			if b.End.Kind != "br" && b.End.Value == obj.ID && escapes[bi] < 0 {
				escapes[bi] = len(b.Instructions)
			}
		}
		for bi, at := range escapes {
			if at >= 0 && (extended || bi == allocBlock || !f.escapeRegionEndsIdentity(obj.ID, bi, allocBlock)) {
				ok = false
			}
		}
		if !ok {
			continue
		}
		virtual := func(bi, ii int) bool { return escapes[bi] < 0 || ii < escapes[bi] }
		for bi, b := range f.Blocks {
			for ii, in := range b.Instructions {
				if virtual(bi, ii) && in.Op == FieldWrite && in.Args[0] == obj.ID && ScalarType(f.FieldType(obj.Type(), in.Literal)) {
					v := defs[in.Args[1]]
					if v.Op != Box {
						ok = false
					} else {
						boxes[v.ID] = true
					}
				}
			}
		}
		if !ok {
			continue
		}
		// A scalar box is removed only if every use is a virtual store or root.
		for bi, b := range f.Blocks {
			if b.End.Kind != "br" {
				delete(boxes, b.End.Value)
			}
			for ii, in := range b.Instructions {
				for j, a := range in.Args {
					if !(in.Op == Root || in.ID == obj.ID || virtual(bi, ii) && in.Op == FieldWrite && j == 1 && in.Args[0] == obj.ID) {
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
		slots := map[string]ValueID{}
		// Entry managed parameter roots must remain first.
		prefix := 0
		for _, t := range f.Params() {
			if ManagedType(t) {
				prefix++
			}
		}
		out.Blocks[0].Instructions = append(out.Blocks[0].Instructions, f.Blocks[0].Instructions[:prefix]...)
		for _, field := range fields {
			if extended && ManagedType(field.Type) {
				continue
			}
			typ, op := StackType(field.Type), Alloca
			if typ == "" {
				typ, op = RootSlotType(field.Type), RootSlot
			}
			slots[field.Name] = out.Emit(0, typ, op, "")
		}
		store := func(b int, field ObjectField, v ValueID, raw bool) {
			op := RootStore
			if ScalarType(field.Type) {
				op = Store
				if !raw {
					v = defs[v].Args[0]
				}
			}
			out.Emit(b, Void, op, "", slots[field.Name], v)
		}
		materialize := func(b int) ValueID {
			args := []ValueID{}
			for _, field := range fields {
				slot := slots[field.Name]
				if ScalarType(field.Type) {
					v := out.Emit(b, field.Type, Load, "", slot)
					if obj.Op == ScalarObjectNew {
						args = append(args, v)
					} else {
						box := out.Emit(b, BoxType(field.Type), Box, "", v)
						out.Emit(b, Void, Root, "", box)
						args = append(args, box)
					}
				} else {
					v := out.Emit(b, field.Type, RootLoad, "", slot)
					out.Emit(b, Void, Root, "", v)
					args = append(args, v)
				}
			}
			id := out.Emit(b, obj.Type(), obj.Op, "", args...)
			out.Emit(b, Void, Root, "", id)
			return id
		}
		for bi, b := range f.Blocks {
			out.Blocks[bi].End = b.End
			var heap ValueID = -1
			start := 0
			if bi == 0 {
				start = prefix
			}
			for off, in := range b.Instructions[start:] {
				ii := start + off
				if escapes[bi] == ii {
					heap = materialize(bi)
				}
				switch {
				case in.ID == obj.ID:
					for i, field := range fields {
						if extended && ManagedType(field.Type) {
							continue
						}
						store(bi, field, in.Args[i], obj.Op == ScalarObjectNew)
					}
					in = Instruction{ID: in.ID, typeRef: standaloneInstructionType(Void), Op: Poll}
				case in.Op == Root && (in.Args[0] == obj.ID || boxes[in.Args[0]]), boxes[in.ID]:
					in = Instruction{ID: in.ID, typeRef: standaloneInstructionType(Void), Op: Poll}
				case virtual(bi, ii) && in.Op == FieldRead && in.Args[0] == obj.ID:
					in.Args = out.operands.copy([]ValueID{slots[in.Literal]})
					in.Literal = ""
					in.Op = Load
					if ManagedType(in.Type()) {
						in.Op = RootLoad
					}
				case virtual(bi, ii) && (in.Op == FieldWrite || in.Op == ScalarFieldWrite) && in.Args[0] == obj.ID:
					store(bi, ObjectField{Name: in.Literal, Type: f.FieldType(obj.Type(), in.Literal)}, in.Args[1], in.Op == ScalarFieldWrite)
					in = Instruction{ID: in.ID, typeRef: standaloneInstructionType(Void), Op: Poll}
				}
				if heap >= 0 {
					in.Args = out.operands.copy(in.Args)
					for j, a := range in.Args {
						if a == obj.ID {
							in.Args[j] = heap
						}
					}
				}
				out.Blocks[bi].Instructions = append(out.Blocks[bi].Instructions, in)
			}
			if escapes[bi] == len(b.Instructions) {
				heap = materialize(bi)
			}
			if heap >= 0 && b.End.Kind == "ret" && b.End.Value == obj.ID {
				out.Blocks[bi].End.Value = heap
			}
		}
		// Scalar field reads previously poll in native lowering; preserve this.
		for bi, b := range out.Blocks {
			var xs []Instruction
			for _, in := range b.Instructions {
				xs = append(xs, in)
				if in.Op == Load {
					old := defs[in.ID]
					if old.Op == FieldRead {
						xs = append(xs, Instruction{ID: out.Next, typeRef: standaloneInstructionType(Void), Op: Poll})
						out.Next++
					}
				}
			}
			out.Blocks[bi].Instructions = xs
		}
		if err := out.VerifyFast(); err == nil {
			return &out
		}
	}
	return f
}

// An escaping block can branch onward only when no continuation can access
// the virtual identity again. Reject cycles/reallocation conservatively.
func (f *Function) escapeRegionEndsIdentity(id ValueID, block, allocation int) bool {
	seen := make([]bool, len(f.Blocks))
	queue := append([]int(nil), f.Blocks[block].End.Targets...)
	for len(queue) > 0 {
		b := queue[0]
		queue = queue[1:]
		if b == block || b == allocation {
			return false
		}
		if seen[b] {
			continue
		}
		seen[b] = true
		bb := f.Blocks[b]
		if bb.End.Kind != "br" && bb.End.Value == id {
			return false
		}
		for _, in := range bb.Instructions {
			for _, arg := range in.Args {
				if arg == id {
					return false
				}
			}
		}
		queue = append(queue, bb.End.Targets...)
	}
	return true
}
