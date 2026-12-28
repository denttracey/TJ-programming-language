package ir

// SignatureArena is a construction-only registry arena. Publish its signatures
// after construction; readers never mutate the arena. Specialization creates
// independent signatures instead of modifying a published registry arena.
type SignatureArena struct {
	types  *typeArena
	params wordSlab[typeID]
	edges  map[signatureEdge]int
	spans  map[int][]typeID
	nodes  int
}

type signatureEdge struct {
	parent int
	typ    typeID
}

// Signature contains only numeric type identities and a capped parameter span.
// Type spelling is decoded at source/ABI boundaries, never used as identity
// across independent arenas.
type Signature struct {
	types    *typeArena
	paramIDs []typeID
	resultID typeID
}

func (a *SignatureArena) New(params []Type, result Type) Signature {
	if a.types == nil {
		a.types = newTypeArena()
	}
	if a.edges == nil {
		a.edges = make(map[signatureEdge]int)
		a.spans = make(map[int][]typeID)
	}
	// Most compiler signatures are small. Keep the IDs on the stack while
	// walking the trie so a new span needs no second round of type lookups.
	var small [24]typeID
	var paramIDs []typeID
	if len(params) <= len(small) {
		paramIDs = small[:len(params)]
	}
	node := 0
	for i, t := range params {
		id := a.types.intern(t)
		if paramIDs != nil {
			paramIDs[i] = id
		}
		edge := signatureEdge{node, id}
		next := a.edges[edge]
		if next == 0 {
			a.nodes++
			next = a.nodes
			a.edges[edge] = next
		}
		node = next
	}
	ids, ok := a.spans[node]
	if !ok {
		ids = a.params.reserve(len(params))
		if paramIDs != nil {
			copy(ids, paramIDs)
		} else {
			// Large signatures avoid scratch allocation on a trie hit.
			for i, t := range params {
				ids[i] = a.types.intern(t)
			}
		}
		a.spans[node] = ids
	}
	return Signature{a.types, ids, a.types.intern(result)}
}
func NewSignature(params []Type, result Type) Signature {
	var a SignatureArena
	return a.New(params, result)
}
func (s Signature) lookup(id typeID) Type {
	if s.types == nil || id == 0 || uint64(id) >= uint64(len(s.types.names)) {
		return ""
	}
	return s.types.names[id]
}
func (s Signature) ParamCount() int { return len(s.paramIDs) }
func (s Signature) Param(i int) Type {
	if i < 0 || i >= len(s.paramIDs) {
		return ""
	}
	return s.lookup(s.paramIDs[i])
}
func (s Signature) Result() Type { return s.lookup(s.resultID) }
func (s Signature) Params() []Type {
	out := make([]Type, len(s.paramIDs))
	for i := range out {
		out[i] = s.Param(i)
	}
	return out
}
