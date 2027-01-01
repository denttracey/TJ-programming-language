package ir

// PromotePrivateReplacements is the narrow -O2 entry point. The general
// private-object pipeline remains an -O3 policy.
func (f *Function) PromotePrivateReplacements() *Function {
	if len(f.Blocks) > 48 || f.Next > 384 {
		return f
	}
	for i := 0; i < 8; i++ {
		next := f.reusePrivateStructArray()
		if next == f {
			break
		}
		f = next
	}
	return f
}

// reusePrivateStructArray keeps a growable managed array and its original
// distinct records, but replaces a fresh, unobservable element assignment
// with checked lookup and native field stores on the old record. All creation,
// publication and identity uses are checked. Unlike stack projection, loaded
// references must not have a scalar use after a replacement on any CFG path.
// No runtime ABI, collector, or locking changes. Local exceptional successors
// retain ordinary assignment (the extra lookup would require a new edge).
func (f *Function) reusePrivateStructArray() *Function {
	var candidates []Instruction
	for _, in := range f.Blocks[0].Instructions {
		if in.Op != ArrayNew || len(in.Args) > 32 {
			continue
		}
		s := f.Objects[ArrayElem(in.Type())]
		if !s.Constructible || len(s.Fields) == 0 || len(s.Fields) > 4 {
			continue
		}
		ok := true
		for _, field := range s.Fields {
			ok = ok && Accessor(field.Type) != ""
		}
		if ok {
			candidates = append(candidates, in)
		}
	}
	if len(candidates) == 0 {
		return f
	}
	type site struct{ b, i int }
	defs := map[ValueID]Instruction{}
	sites := map[ValueID]site{}
	pred := make([][]int, len(f.Blocks))
	for bi, b := range f.Blocks {
		for ii, in := range b.Instructions {
			if in.Op == ErrorPending {
				return f
			}
			defs[in.ID] = in
			sites[in.ID] = site{bi, ii}
		}
		for _, target := range b.End.Targets {
			pred[target] = append(pred[target], bi)
		}
	}
	for _, obj := range candidates {
		elem := ArrayElem(obj.Type())
		fields := f.Objects[elem].Fields
		aliases := map[ValueID]bool{obj.ID: true}
		for _, b := range f.Blocks {
			for _, in := range b.Instructions {
				if in.Op == RuntimeCall && in.Literal == "iterationSequence" && len(in.Args) == 1 && in.Args[0] == obj.ID && in.Type() == obj.Type() {
					aliases[in.ID] = true
				}
			}
		}
		owners := map[ValueID]ValueID{}
		writes := map[ValueID]Instruction{}
		reads := map[ValueID]bool{}
		ok := true
		add := func(a, use ValueID) {
			ctor := defs[a]
			if _, exists := owners[a]; exists || ctor.Op != ScalarObjectNew || ctor.Type() != elem ||
				sites[a].b != sites[use].b || sites[a].i >= sites[use].i {
				ok = false
			}
			owners[a] = use
		}
		for _, a := range obj.Args {
			add(a, obj.ID)
		}
		for _, b := range f.Blocks {
			for _, in := range b.Instructions {
				if len(in.Args) == 0 || !aliases[in.Args[0]] {
					continue
				}
				switch {
				case in.Op == RuntimeCall && in.Literal == "push" && in.Args[0] == obj.ID:
					add(in.Args[1], in.ID)
				case in.Op == ArrayWrite && in.Literal == "raw" && in.Args[0] == obj.ID:
					add(in.Args[2], in.ID)
					writes[in.ID] = defs[in.Args[2]]
				case in.Op == ArrayRead && in.Literal == "raw":
					reads[in.ID] = true
				}
			}
		}
		if !ok || len(writes) == 0 || len(writes) > 8 || len(reads) > 32 {
			continue
		}
		var uses []Instruction
		for _, b := range f.Blocks {
			_, owned := owners[b.End.Value]
			if b.End.Kind != "br" && (aliases[b.End.Value] || owned || reads[b.End.Value]) {
				ok = false
			}
			for _, in := range b.Instructions {
				for j, a := range in.Args {
					if use, owned := owners[a]; owned && !(in.ID == use || (j == 0 && in.Op == Root)) {
						ok = false
					}
					if aliases[a] {
						allowed := j == 0 && (in.Op == Root ||
							(in.Op == ArrayRead && in.Literal == "raw") ||
							(in.Op == ArrayWrite && in.Literal == "raw" && a == obj.ID) ||
							(in.Op == RuntimeCall && ((in.Literal == "push" && a == obj.ID) ||
								(in.Literal == "iterationSequence" && aliases[in.ID]))) ||
							((in.Op == RawPacked || in.Op == RuntimeCall) && (in.Literal == "len" || in.Literal == "sequenceLen")))
						ok = ok && allowed
					}
					if reads[a] {
						if j == 0 && in.Op == FieldRead && Accessor(in.Type()) != "" {
							uses = append(uses, in)
						} else if j != 0 || in.Op != Root {
							ok = false
						}
					}
				}
			}
		}
		if !ok || len(uses) > 32 {
			continue
		}
		// Walk backwards from each field use to the defining array read.
		// A replacement on any path, including a loop backedge, invalidates
		// the old reference. A re-executed read ends that path (new value).
		for _, use := range uses {
			read := use.Args[0]
			start := sites[use.ID]
			seen := make([]bool, len(f.Blocks))
			work := []site{{start.b, start.i - 1}}
			for len(work) > 0 && ok {
				at := work[len(work)-1]
				work = work[:len(work)-1]
				stopped := false
				for i := at.i; i >= 0; i-- {
					in := f.Blocks[at.b].Instructions[i]
					if in.ID == read {
						stopped = true
						break
					}
					if _, write := writes[in.ID]; write {
						ok = false
						break
					}
				}
				if !stopped && ok {
					for _, b := range pred[at.b] {
						if !seen[b] {
							seen[b] = true
							work = append(work, site{b, len(f.Blocks[b].Instructions) - 1})
						}
					}
				}
			}
		}
		if !ok {
			continue
		}
		removed := map[ValueID]bool{}
		for _, ctor := range writes {
			removed[ctor.ID] = true
		}
		out := f.newSameSignature()
		out.Next = f.Next
		out.Blocks = make([]Block, len(f.Blocks))
		for bi, b := range f.Blocks {
			out.Blocks[bi].End = b.End
			for _, in := range b.Instructions {
				if ctor, replace := writes[in.ID]; replace {
					// Evaluate all original field expressions before the
					// checked index lookup; no store on a failed lookup.
					old := out.Emit(bi, elem, ArrayRead, "raw", in.Args[0], in.Args[1])
					out.Emit(bi, Void, Root, "", old)
					for i, field := range fields {
						out.Emit(bi, Void, ScalarFieldWrite, field.Name, old, ctor.Args[i])
					}
					in = Instruction{ID: in.ID, typeRef: standaloneInstructionType(Void), Op: Poll}
				} else if removed[in.ID] || (in.Op == Root && removed[in.Args[0]]) {
					in = Instruction{ID: in.ID, typeRef: standaloneInstructionType(Void), Op: Poll}
				}
				out.Blocks[bi].Instructions = append(out.Blocks[bi].Instructions, in)
			}
		}
		if err := out.VerifyFast(); err == nil {
			return out
		}
	}
	return f
}
