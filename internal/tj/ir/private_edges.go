package ir

import "strconv"

// A nonpublished entry object with only identical field writes retains its
// initial edges on every CFG path, even if a collection promotes it. Removing
// an unchanged edge is safe irrespective of the object's generation. Returns
// publish only on function exit; other uses (including aliases) disqualify.
func (f *Function) privateIdenticalEdges() map[ValueID]bool {
	result := map[ValueID]bool{}
	if len(f.Blocks) < 2 || f.Next > 384 || len(f.Blocks) > 48 {
		return result
	}
	var owners []Instruction
	defs := make(map[ValueID]Instruction)
	for _, b := range f.Blocks {
		for _, in := range b.Instructions {
			defs[in.ID] = in
			if in.Op == ObjectNew || in.Op == ArrayNew {
				owners = append(owners, in)
			}
		}
	}
	for _, obj := range owners {
		if obj.Op == ArrayNew {
			for _, w := range f.privateIdenticalArrayEdges(obj, defs) {
				result[w] = true
			}
			continue
		}
		if obj.Op != ObjectNew {
			continue
		}
		fields := f.Objects[obj.Type()].Fields
		var writes []ValueID
		ok := true
		for _, b := range f.Blocks {
			if b.End.Kind == "cond" && b.End.Value == obj.ID {
				ok = false
			}
			for _, in := range b.Instructions {
				for j, a := range in.Args {
					if a != obj.ID {
						continue
					}
					if j == 0 && (in.Op == Root || in.Op == RootClear || in.Op == FieldRead) {
						continue
					}
					if j == 0 && in.Op == FieldWrite && in.Args[1] != obj.ID {
						identical := false
						for k, field := range fields {
							if field.Name == in.Literal && obj.Args[k] == in.Args[1] {
								identical = true
								break
							}
						}
						if identical {
							writes = append(writes, in.ID)
							continue
						}
					}
					ok = false
				}
			}
		}
		if ok {
			for _, v := range writes {
				result[v] = true
			}
		}
	}
	return result
}

// Same-edge array writes need neither a barrier nor a heap mutation. Reject
// any possible alias, resize, differing write, or nonconstant index.
func (f *Function) privateIdenticalArrayEdges(obj Instruction, defs map[ValueID]Instruction) []ValueID {
	var writes []ValueID
	for _, b := range f.Blocks {
		if b.End.Kind == "cond" && b.End.Value == obj.ID {
			return nil
		}
		for _, in := range b.Instructions {
			for j, arg := range in.Args {
				if arg != obj.ID {
					continue
				}
				if j == 0 && (in.Op == Root || in.Op == RootClear || in.Op == ArrayRead) {
					continue
				}
				if j == 0 && in.Op == ArrayWrite && in.Args[2] != obj.ID {
					if in.Literal == "raw" && !ManagedType(ArrayElem(obj.Type())) {
						return nil
					}
					c := defs[in.Args[1]]
					if c.Op == Box {
						c = defs[c.Args[0]]
					}
					n, e := strconv.Atoi(c.Literal)
					if c.Op == Const && c.Type() == Int && e == nil && n >= 0 && n < len(obj.Args) && obj.Args[n] == in.Args[2] {
						writes = append(writes, in.ID)
						continue
					}
				}
				return nil
			}
		}
	}
	return writes
}
