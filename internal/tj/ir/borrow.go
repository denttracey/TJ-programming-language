package ir

// BorrowDependency identifies a callee parameter whose proof must remain
// valid. BorrowFacts is deliberately narrower than general field effects:
// no managed phi, heap store or unknown operation is admitted. Conflicting
// traced-local origins are independently analyzed under a bounded work budget.
type BorrowDependency struct {
	Target    string
	Parameter int
}

type BorrowFact struct {
	Safe         bool
	Dependencies []BorrowDependency
}

// BorrowFacts derives non-capture facts from a verified typed graph. Callers
// must solve the dependencies to convergence before consuming a proof.
func (f *Function) BorrowFacts() []BorrowFact {
	facts := make([]BorrowFact, f.ParamCount())
	for p, t := range f.Params() {
		facts[p].Safe = ManagedType(t)
	}
	// Build alias edges for widening and traced locals. Root slot IDs act as
	// joins over all stores (flow-insensitive, intentionally conservative).
	// A conflict invalidates every incoming parameter proof. Unknown stores
	// cannot hide a supported origin; unknown uses of a parameter are sinks.
	types := make([]Type, f.Next)
	copy(types, f.Params())
	origins := make([]int, f.Next)
	edges := make(map[ValueID][]ValueID)
	queue := make([]ValueID, 0, f.ParamCount())
	conflicts := make([]bool, f.ParamCount())
	for p, fact := range facts {
		if fact.Safe {
			origins[p] = p + 1
			queue = append(queue, ValueID(p))
		}
	}
	for _, b := range f.Blocks {
		for _, in := range b.Instructions {
			types[in.ID] = in.Type()
			switch in.Op {
			case Widen, RootLoad, TypeCast:
				edges[in.Args[0]] = append(edges[in.Args[0]], in.ID)
			case ArrayRead, MapRead, FieldRead:
				if ManagedType(in.Type()) {
					edges[in.Args[0]] = append(edges[in.Args[0]], in.ID)
				}
			case RootStore:
				edges[in.Args[1]] = append(edges[in.Args[1]], in.Args[0])
			}
		}
	}
	for head := 0; head < len(queue); head++ {
		v := queue[head]
		origin := origins[v]
		if origin < 1 {
			continue
		}
		for _, alias := range edges[v] {
			previous := origins[alias]
			if previous == 0 {
				origins[alias] = origin
				queue = append(queue, alias)
			} else if previous != origin {
				facts[origin-1].Safe = false
				conflicts[origin-1] = true
				if previous > 0 {
					facts[previous-1].Safe = false
					conflicts[previous-1] = true
				}
				origins[alias] = -1
			}
		}
	}
	for _, b := range f.Blocks {
		if b.End.Kind != "br" && int(b.End.Value) >= 0 && int(b.End.Value) < len(origins) && origins[b.End.Value] > 0 {
			facts[origins[b.End.Value]-1].Safe = false
		}
		for _, in := range b.Instructions {
			for a, v := range in.Args {
				// Slot addresses are plumbing, not uses of the stored value.
				if a == 0 && (in.Op == RootStore || in.Op == RootLoad) {
					continue
				}
				p := origins[v] - 1
				if p < 0 || !facts[p].Safe {
					continue
				}
				fact := &facts[p]
				f.borrowUse(fact, types, in, a)
			}
		}
	}
	// A join of multiple parameters is not itself a capture. Revisit only
	// affected origins using independent reachability, bounded by graph size.
	// Each origin sees all stores/loads, regardless of traversal order.
	if int64(f.Next)*int64(f.ParamCount()) <= 65536 {
		seenAlias := make([]bool, f.Next)
		for p, conflict := range conflicts {
			if !conflict {
				continue
			}
			clear(seenAlias)
			queue = append(queue[:0], ValueID(p))
			seenAlias[p] = true
			for h := 0; h < len(queue); h++ {
				for _, alias := range edges[queue[h]] {
					if !seenAlias[alias] {
						seenAlias[alias] = true
						queue = append(queue, alias)
					}
				}
			}
			fact := BorrowFact{Safe: true}
			for _, b := range f.Blocks {
				if b.End.Kind != "br" && b.End.Value >= 0 && b.End.Value < f.Next && seenAlias[b.End.Value] {
					fact.Safe = false
				}
				for _, in := range b.Instructions {
					for a, v := range in.Args {
						if !seenAlias[v] || (a == 0 && (in.Op == RootStore || in.Op == RootLoad)) {
							continue
						}
						f.borrowUse(&fact, types, in, a)
					}
				}
			}
			facts[p] = fact
		}
	}
	return facts
}

// borrowUse is the closed noncapture transfer policy shared by both analyses.
func (f *Function) borrowUse(fact *BorrowFact, types []Type, in Instruction, a int) {
	switch {
	case in.Op == Call:
		fact.Dependencies = append(fact.Dependencies, BorrowDependency{Target: DirectCallSymbol(in.Literal), Parameter: a})
	case in.Op == MethodCall || in.Op == ClassInit:
		schema := f.Objects[types[in.Args[0]]]
		method := schema.Init
		if in.Op == MethodCall {
			method = schema.Methods[in.Literal]
		}
		if method.Symbol == "" {
			fact.Safe = false
		} else {
			fact.Dependencies = append(fact.Dependencies, BorrowDependency{Target: "tj_method_" + method.Symbol, Parameter: a})
		}
	case (in.Op == Root || in.Op == RootClear || in.Op == Unbox || in.Op == Widen || in.Op == TypeCast) && a == 0:
	case in.Op == RootStore && a == 1:
	case in.Op == StringBinary || in.Op == DynamicEq:
	case in.Op == RuntimeCall && a == 0 && (in.Literal == "len" || in.Literal == "toInt" || in.Literal == "parseInt"):
	case (in.Op == ArrayRead || in.Op == MapRead || in.Op == FieldRead) && (ScalarType(in.Type()) || a == 0 && ManagedType(in.Type())):
	default:
		fact.Safe = false
	}
}

// ResolveBorrowFacts computes a greatest fixed point over the retained
// module's parameter dependencies. Missing/unknown callees fail closed;
// a closed recursive component remains safe only if every local fact is safe.
func ResolveBorrowFacts(module map[string][]BorrowFact) map[BorrowDependency]bool {
	safe := map[BorrowDependency]bool{}
	reverse := map[BorrowDependency][]BorrowDependency{}
	queue := []BorrowDependency{}
	for name, facts := range module {
		for p, fact := range facts {
			key := BorrowDependency{name, p}
			safe[key] = fact.Safe
			if !fact.Safe {
				queue = append(queue, key)
			}
			for _, dep := range fact.Dependencies {
				reverse[dep] = append(reverse[dep], key)
			}
		}
	}
	for dep := range reverse {
		if _, ok := safe[dep]; !ok {
			queue = append(queue, dep)
		}
	}
	for head := 0; head < len(queue); head++ {
		for _, caller := range reverse[queue[head]] {
			if safe[caller] {
				safe[caller] = false
				queue = append(queue, caller)
			}
		}
	}
	return safe
}
