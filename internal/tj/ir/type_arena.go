package ir

// typeID is local to a function verification arena. Zero is invalid.
// Composite nodes carry numeric child identities, not concatenated type strings.
type typeID uint32
type typeNode struct {
	kind      uint8
	key, elem typeID
	count     int
	atom      Type
}
type typeArena struct {
	names  []Type
	nodes  []typeNode
	byName map[Type]typeID
	byNode map[typeNode]typeID
}

func newTypeArena() *typeArena {
	return &typeArena{names: []Type{""}, nodes: []typeNode{{}}, byName: make(map[Type]typeID), byNode: make(map[typeNode]typeID)}
}
func (a *typeArena) intern(t Type) typeID {
	if t == "" {
		return 0
	}
	if id := a.byName[t]; id != 0 {
		return id
	}
	n := typeNode{kind: 1, atom: t}
	switch {
	case ArrayElem(t) != "":
		n = typeNode{kind: 2, elem: a.intern(ArrayElem(t))}
	case MapElem(t) != "":
		n = typeNode{kind: 3, key: a.intern(MapKey(t)), elem: a.intern(MapElem(t))}
	case RootSlotElem(t) != "":
		n = typeNode{kind: 4, elem: a.intern(RootSlotElem(t))}
	case BoxElem(t) != "":
		n = typeNode{kind: 5, elem: a.intern(BoxElem(t))}
	case NativeOutputElem(t) != "":
		n = typeNode{kind: 9, elem: a.intern(NativeOutputElem(t))}
	case SlotType(t) != "":
		n = typeNode{kind: 6, elem: a.intern(SlotType(t))}
	default:
		if e, c := StackArrayParts(t); c != 0 {
			n = typeNode{kind: 7, elem: a.intern(e), count: c}
		} else if ObjectName(t) != "" {
			n = typeNode{kind: 8, atom: Type(ObjectName(t))}
		}
	}
	if id := a.byNode[n]; id != 0 {
		a.byName[t] = id
		return id
	}
	id := typeID(len(a.names))
	a.names = append(a.names, t)
	a.nodes = append(a.nodes, n)
	a.byName[t] = id
	a.byNode[n] = id
	return id
}

// instructionType is a numeric reference into a graph-owned structural arena.
// The arena is append-only during lowering, then immutable when shared with
// another graph. Optimizers may copy references without copying type strings.
// A new graph uses its own arena for newly constructed instructions.
type instructionType struct {
	arena *typeArena
	id    typeID
}

func (in Instruction) Type() Type {
	if in.typeRef.arena == nil || int(in.typeRef.id) >= len(in.typeRef.arena.names) {
		return ""
	}
	return in.typeRef.arena.names[in.typeRef.id]
}
func (f *Function) instructionType(t Type) instructionType {
	if f.types == nil {
		f.types = newTypeArena()
	}
	return instructionType{f.types, f.types.intern(t)}
}

// Synthetic constants and polls do not need a new arena. This table is never
// mutated after initialization; uncommon standalone types own a private arena.
var scalarInstructionTypes = func() *typeArena {
	a := newTypeArena()
	for _, t := range []Type{Int, Bool, Float, StackInt, StackBool, StackFloat, Void, NullBox, String, Any, Bytes, ByteArray, Unit} {
		a.intern(t)
	}
	return a
}()

func standaloneInstructionType(t Type) instructionType {
	if t == "" {
		return instructionType{}
	}
	if id := scalarInstructionTypes.byName[t]; id != 0 {
		return instructionType{scalarInstructionTypes, id}
	}
	a := newTypeArena()
	return instructionType{a, a.intern(t)}
}
