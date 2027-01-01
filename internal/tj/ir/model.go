// Package ir represents typed scalar instructions and control flow independently of LLVM text.
package ir

import (
	"fmt"
	"strconv"
	"strings"
	"sync"

	"tjlang/internal/tj/knob"
)

type Type string

const (
	Int        Type = "i64"
	Bool       Type = "i1"
	Float      Type = "double"
	StackInt   Type = "stack.i64"
	StackBool  Type = "stack.i1"
	StackFloat Type = "stack.double"
	Void       Type = "void"
	NullBox    Type = "box.null"
	String     Type = "string"
	Any        Type = "any"
	Bytes      Type = "bytes"
	ByteArray  Type = "bytearray"
	Unit       Type = "unit"
	Task       Type = "task"
	ErrorValue Type = "error"
)

// Op is the shared numeric SSA opcode (the same IDs as sirOpcodeID in
// selfhost/ir/model.tj). Zero is invalid; textual names exist only at the
// diagnostic/LLVM formatting boundary, not in every mutable instruction.
type Op uint8

const (
	Const            Op = 1
	Add              Op = 2
	Sub              Op = 3
	Mul              Op = 4
	Div              Op = 5
	Rem              Op = 6
	Neg              Op = 7
	Not              Op = 8
	Eq               Op = 9
	Ne               Op = 10
	Lt               Op = 11
	Le               Op = 12
	Gt               Op = 13
	Ge               Op = 14
	Phi              Op = 15
	Poll             Op = 16
	Alloca           Op = 17
	Load             Op = 18
	Store            Op = 19
	Root             Op = 20
	RootClear        Op = 21
	RootLoad         Op = 22
	RootSlot         Op = 23
	RootStore        Op = 24
	Box              Op = 25
	StringNew        Op = 26
	ObjectNew        Op = 27
	ClassNew         Op = 28
	ClassInit        Op = 29
	MethodCall       Op = 30
	FieldRead        Op = 31
	FieldWrite       Op = 32
	ArrayNew         Op = 33
	ArrayRead        Op = 34
	ArrayWrite       Op = 35
	MapNew           Op = 36
	MapRead          Op = 37
	MapWrite         Op = 38
	StackArrayNew    Op = 39
	StackArrayRead   Op = 40
	StackArrayWrite  Op = 41
	Call             Op = 42
	Null             Op = 43
	IntToFloat       Op = 44
	RuntimeCall      Op = 45
	Unbox            Op = 46
	Widen            Op = 47
	RawPacked        Op = 48
	StringBinary     Op = 49
	ErrorPending     Op = 50
	TakeError        Op = 51
	RaiseError       Op = 52
	TypeCast         Op = 53
	DynamicEq        Op = 54
	TaskSpawn        Op = 55
	ScalarFieldWrite Op = 56
	ScalarObjectNew  Op = 57
	BitAnd           Op = 58
	BitOr            Op = 59
	BitXor           Op = 60
	Shl              Op = 61
	AShr             Op = 62
	IntegerCast      Op = 63
	FixedBinary      Op = 64
	FixedText        Op = 65
	FFIHandler       Op = 66
)

var opcodeNames = [...]string{
	Const:            "const",
	Add:              "add",
	Sub:              "sub",
	Mul:              "mul",
	Div:              "div",
	Rem:              "rem",
	Neg:              "neg",
	Not:              "not",
	Eq:               "eq",
	Ne:               "ne",
	Lt:               "slt",
	Le:               "sle",
	Gt:               "sgt",
	Ge:               "sge",
	Phi:              "phi",
	Poll:             "poll",
	Alloca:           "alloca",
	Load:             "load",
	Store:            "store",
	Root:             "root",
	RootClear:        "root.clear",
	RootLoad:         "root.load",
	RootSlot:         "root.slot",
	RootStore:        "root.store",
	Box:              "box",
	StringNew:        "string.new",
	ObjectNew:        "object.new",
	ClassNew:         "class.new",
	ClassInit:        "class.init",
	MethodCall:       "method.call",
	FieldRead:        "field.read",
	FieldWrite:       "field.write",
	ArrayNew:         "array.new",
	ArrayRead:        "array.read",
	ArrayWrite:       "array.write",
	MapNew:           "map.new",
	MapRead:          "map.read",
	MapWrite:         "map.write",
	StackArrayNew:    "stack.array.new",
	StackArrayRead:   "stack.array.read",
	StackArrayWrite:  "stack.array.write",
	Call:             "call",
	Null:             "null",
	IntToFloat:       "sitofp",
	RuntimeCall:      "runtime.call",
	Unbox:            "unbox",
	Widen:            "widen",
	RawPacked:        "packed.raw",
	StringBinary:     "string.binary",
	ErrorPending:     "error.pending",
	TakeError:        "error.take",
	RaiseError:       "error.raise",
	TypeCast:         "type.cast",
	DynamicEq:        "dynamic.eq",
	TaskSpawn:        "task.spawn",
	ScalarFieldWrite: "field.write.scalar",
	ScalarObjectNew:  "object.new.scalar",
	BitAnd:           "and",
	BitOr:            "or",
	BitXor:           "xor",
	Shl:              "shl",
	AShr:             "ashr",
	IntegerCast:      "integer.cast",
	FixedBinary:      "fixed.binary",
	FixedText:        "fixed.text",
	FFIHandler:       "ffi.handler",
}

func (op Op) String() string {
	if int(op) >= len(opcodeNames) {
		return ""
	}
	return opcodeNames[op]
}

type ValueID int32

// Value IDs are nonnegative, with parameter IDs occupying the first range.
type Instruction struct {
	ID       ValueID
	typeRef  instructionType
	Op       Op
	Args     []ValueID
	Literal  string
	Incoming []int // predecessor block per phi argument
}
type Terminator struct {
	Kind    string
	Value   ValueID
	Targets []int
}
type Block struct {
	Instructions []Instruction
	End          Terminator
}

// Object schemas are supplied by the checked source program, not inferred from
// arbitrary IR operands. Constructors and method calls use checked signatures.
type ObjectField struct {
	Name string
	Type Type
}
type MethodSignature struct {
	Symbol string
	Signature
}
type ObjectSchema struct {
	Fields             []ObjectField
	Constructible      bool // struct literal
	ClassConstructible bool // class with supported initializer ABI
	Init               MethodSignature
	Methods            map[string]MethodSignature
	Upcasts            []Type
	Parent             Type
	StaticMethods      map[string]MethodSignature
}
type Function struct {
	// Immutable after a native ABI clone is published.
	nativeMutations    []int
	nativeResultFields []ObjectField
	nativeOutputFields []ObjectField
	types              *typeArena
	operands           wordSlab[ValueID]
	predecessors       wordSlab[int]
	Name               string
	Signature
	Blocks     []Block
	Next       ValueID
	Signatures map[string]Signature
	Objects    map[Type]ObjectSchema
}

func New(name string, params []Type, result Type) *Function {
	arena := newTypeArena()
	sigs := SignatureArena{types: arena}
	return &Function{types: arena, Name: name, Signature: sigs.New(params, result), Blocks: []Block{{}}, Next: ValueID(len(params))}
}

// NewWithSignature shares the published immutable signature rather than
// materializing and re-interning its parameter types for each function.
func NewWithSignature(name string, sig Signature) *Function {
	return &Function{types: newTypeArena(), Name: name, Signature: sig, Blocks: []Block{{}}, Next: ValueID(sig.ParamCount())}
}

// Share immutable signatures while keeping instruction arenas private.
func (f *Function) newSameSignature() *Function {
	return &Function{types: newTypeArena(), Name: f.Name, Signature: f.Signature, Blocks: []Block{{}}, Next: ValueID(f.ParamCount()), Signatures: f.Signatures, Objects: f.Objects}
}
func (f *Function) AddBlock() int { f.Blocks = append(f.Blocks, Block{}); return len(f.Blocks) - 1 }
func (f *Function) Emit(b int, typ Type, op Op, lit string, args ...ValueID) ValueID {
	id := f.Next
	f.Next++
	f.Blocks[b].Instructions = append(f.Blocks[b].Instructions, Instruction{ID: id, typeRef: f.instructionType(typ), Op: op, Args: f.operands.copy(args), Literal: lit})
	return id
}
func (f *Function) EmitPhi(b int, typ Type, args []ValueID, predecessors []int) ValueID {
	id := f.Emit(b, typ, Phi, "", args...)
	f.Blocks[b].Instructions[len(f.Blocks[b].Instructions)-1].Incoming = f.predecessors.copy(predecessors)
	return id
}

// Root slots are private addresses inside the GC frame, never managed values.
func RootSlotType(t Type) Type {
	if ManagedType(t) && ValueType(t) {
		return Type("rootslot." + string(t))
	}
	return ""
}
func RootSlotElem(t Type) Type {
	e := Type(strings.TrimPrefix(string(t), "rootslot."))
	if RootSlotType(e) == t {
		return e
	}
	return ""
}
func StackType(t Type) Type {
	if ScalarType(t) {
		return Type("stack." + string(t))
	}
	return ""
}

// NativeOutputType is a scalar-only caller-owned write-only return address.
// It is distinct from ordinary local storage and never a managed root.
func NativeOutputType(t Type) Type {
	if ScalarType(t) && FixedWidth(t) == 0 {
		return Type("native.out." + string(t))
	}
	return ""
}
func NativeOutputElem(t Type) Type {
	v := Type(strings.TrimPrefix(string(t), "native.out."))
	if NativeOutputType(v) == t && ScalarType(v) {
		return v
	}
	return ""
}

// NativeAggregateOutputElem accepts either a scalar out address or a traced
// caller-frame slot. The latter must never be rendered as an ordinary alloca.
func NativeAggregateOutputElem(t Type) Type {
	if e := RootSlotElem(t); e != "" {
		return e
	}
	return NativeOutputElem(t)
}
func NativeAggregateOutputType(t Type) Type {
	if ManagedType(t) {
		return RootSlotType(t)
	}
	return NativeOutputType(t)
}
func SlotType(t Type) Type {
	if v := NativeOutputElem(t); v != "" {
		return v
	}
	v := Type(strings.TrimPrefix(string(t), "stack."))
	if t == StackType(v) && ScalarType(v) {
		return v
	}
	return ""
}

// Stack array handles cannot occur in source signatures, roots, boxes, fields,
// or phi nodes. A sentinel slot gives out-of-range scalar reads zero and
// out-of-range writes no effect, matching TJ's heap array semantics.
func StackArrayType(elem Type, n int) Type {
	if !ScalarType(elem) || n < 1 || n > 32 {
		return ""
	}
	return Type(fmt.Sprintf("stack.array.%d.%s", n, elem))
}
func StackArrayParts(t Type) (Type, int) {
	if !strings.HasPrefix(string(t), "stack.array.") {
		return "", 0
	}
	count, elem, ok := strings.Cut(string(t)[12:], ".")
	if !ok {
		return "", 0
	}
	n, e := strconv.Atoi(count)
	if e != nil || StackArrayType(Type(elem), n) != t {
		return "", 0
	}
	return Type(elem), n
}
func ArrayType(elem Type) Type {
	if FixedWidth(elem) == 0 && ValueType(elem) {
		return Type("array." + string(elem))
	}
	return ""
}

// SequenceElem extends indexed reads, but not array allocation or array writes.
func SequenceElem(t Type) Type {
	switch t {
	case String:
		return String
	case Bytes, ByteArray:
		return Int
	}
	return ArrayElem(t)
}

// RawIndexable accepts only typed arrays and scalar byte-sequence reads.
// The checked raw integer accessor already handles byte sequences through
// its non-retaining stack-key fallback; strings and maps stay boxed.
func RawIndexable(t, elem Type) bool {
	return elem != "" && (ArrayElem(t) == elem || ((t == Bytes || t == ByteArray) && elem == Int))
}

func ArrayElem(t Type) Type {
	if strings.HasPrefix(string(t), "array.") {
		v := Type(string(t)[6:])
		if FixedWidth(v) == 0 && ValueType(v) {
			return v
		}
	}
	return ""
}
func BoxType(t Type) Type {
	if ScalarType(t) && FixedWidth(t) == 0 {
		return Type("box." + string(t))
	}
	return ""
}
func BoxElem(t Type) Type {
	v := Type(strings.TrimPrefix(string(t), "box."))
	if ScalarType(v) && BoxType(v) == t {
		return v
	}
	return ""
}
func KeyType(t Type) bool    { return (ScalarType(t) && FixedWidth(t) == 0) || t == String || t == Any }
func MapType(elem Type) Type { return TypedMap(Int, elem) }
func TypedMap(key, elem Type) Type {
	if KeyType(key) && FixedWidth(elem) == 0 && ValueType(elem) {
		return Type("map." + string(key) + "." + string(elem))
	}
	return ""
}
func mapParts(t Type) (Type, Type) {
	if !strings.HasPrefix(string(t), "map.") {
		return "", ""
	}
	key, elem, ok := strings.Cut(string(t)[4:], ".")
	if ok && KeyType(Type(key)) && FixedWidth(Type(elem)) == 0 && ValueType(Type(elem)) {
		return Type(key), Type(elem)
	}
	return "", ""
}
func MapElem(t Type) Type { _, e := mapParts(t); return e }
func MapKey(t Type) Type  { k, _ := mapParts(t); return k }
func StorageType(t Type) Type {
	if ScalarType(t) {
		return BoxType(t)
	}
	if ValueType(t) {
		return t
	}
	return ""
}
func ObjectType(name string) Type {
	if ValidSymbol(name) {
		return Type("object." + name)
	}
	return ""
}
func ObjectName(t Type) string {
	n := strings.TrimPrefix(string(t), "object.")
	if ValidSymbol(n) && ObjectType(n) == t {
		return n
	}
	return ""
}
func (f *Function) FieldType(t Type, name string) Type {
	if ObjectName(t) == "" {
		return ""
	}
	for _, field := range f.Objects[t].Fields {
		if field.Name == name {
			return field.Type
		}
	}
	return ""
}
func (f *Function) validValueType(t Type) bool {
	if ObjectName(t) != "" {
		_, ok := f.Objects[t]
		return ok
	}
	if elem := ArrayElem(t); elem != "" {
		return f.validValueType(elem)
	}
	if elem := MapElem(t); elem != "" {
		return f.validValueType(elem)
	}
	return ValueType(t)
}

func ValueType(t Type) bool {
	return ScalarType(t) || t == String || t == Any || t == Bytes || t == ByteArray || t == Unit || t == Task || t == ErrorValue || ArrayElem(t) != "" || MapElem(t) != "" || ObjectName(t) != ""
}
func ManagedType(t Type) bool {
	return ArrayElem(t) != "" || MapElem(t) != "" || BoxElem(t) != "" || ObjectName(t) != "" || t == NullBox || t == String || t == Any || t == Bytes || t == ByteArray || t == Unit || t == Task || t == ErrorValue
}
func LLVMType(t Type) Type {
	switch t {
	case UInt64:
		return Int
	case SInt8:
		return UInt8
	case SInt16:
		return UInt16
	case SInt32:
		return UInt32
	}
	if ManagedType(t) || SlotType(t) != "" || RootSlotElem(t) != "" {
		return "ptr"
	}
	return t
}
func Accessor(t Type) string {
	switch t {
	case Int:
		return "int"
	case Float:
		return "float"
	case Bool:
		return "bool"
	}
	return ""
}

func ScalarType(t Type) bool { return t == Int || t == Bool || t == Float || FixedWidth(t) != 0 }

func IsCompare(op Op) bool {
	switch op {
	case Eq, Ne, Lt, Le, Gt, Ge:
		return true
	}
	return false
}

// CFG contains predecessor edges and dominator-tree DFS intervals. Entry is
// block zero. Nonentry blocks must be reachable; entry may not have predecessors.
type CFG struct {
	Pred         [][]int
	Enter, Leave []int
}

func (f *Function) ControlFlow() (CFG, error) {
	n := len(f.Blocks)
	bad := func(s string) (CFG, error) { return CFG{}, fmt.Errorf("TJ IR %s: %s", f.Name, s) }
	if n == 0 {
		return bad("empty CFG")
	}
	c := CFG{Pred: make([][]int, n), Enter: make([]int, n), Leave: make([]int, n)}
	// Count edges before constructing one contiguous predecessor arena.
	counts := make([]int, n)
	edges := 0
	for _, b := range f.Blocks {
		count := 0
		switch b.End.Kind {
		case "ret", "raise":
		case "cond":
			count = 2
		case "br":
			count = 1
		default:
			return bad("missing terminator")
		}
		if len(b.End.Targets) != count {
			return bad("invalid branch arity")
		}
		for j, t := range b.End.Targets {
			if t <= 0 || t >= n || (j > 0 && t == b.End.Targets[0]) {
				return bad("invalid or duplicate branch target")
			}
			counts[t]++
			edges++
		}
	}
	if n == 1 {
		c.Enter[0], c.Leave[0] = 1, 1
		return c, nil
	}
	pred := make([]int, edges)
	offset := 0
	for i, count := range counts {
		c.Pred[i] = pred[offset : offset : offset+count]
		offset += count
	}
	for bi, b := range f.Blocks {
		for _, t := range b.End.Targets {
			c.Pred[t] = append(c.Pred[t], bi)
		}
	}
	// Reverse postorder iterative immediate dominators, O(V+E) storage.
	seen := make([]bool, n)
	seen[0] = true
	stack := []int{0}
	next := make([]int, n)
	post := make([]int, 0, n)
	for len(stack) > 0 {
		b := stack[len(stack)-1]
		if next[b] < len(f.Blocks[b].End.Targets) {
			t := f.Blocks[b].End.Targets[next[b]]
			next[b]++
			if !seen[t] {
				seen[t] = true
				stack = append(stack, t)
			}
		} else {
			post = append(post, b)
			stack = stack[:len(stack)-1]
		}
	}
	if len(post) != n {
		return bad("unreachable block")
	}
	rank, idom := make([]int, n), make([]int, n)
	for i := 0; i < n; i++ {
		rank[post[n-i-1]] = i
		idom[i] = -1
	}
	idom[0] = 0
	for changed := true; changed; {
		changed = false
		for i := 1; i < n; i++ {
			b := post[n-i-1]
			p := -1
			for _, q := range c.Pred[b] {
				if idom[q] < 0 {
					continue
				}
				if p < 0 {
					p = q
					continue
				}
				x, y := p, q
				for x != y {
					for rank[x] > rank[y] {
						x = idom[x]
					}
					for rank[y] > rank[x] {
						y = idom[y]
					}
				}
				p = x
			}
			if idom[b] != p {
				idom[b] = p
				changed = true
			}
		}
	}
	tree := make([][]int, n)
	clear(counts)
	for b := 1; b < n; b++ {
		if idom[b] < 0 {
			return bad("missing dominator")
		}
		counts[idom[b]]++
	}
	children := make([]int, n-1)
	offset = 0
	for i, count := range counts {
		tree[i] = children[offset : offset : offset+count]
		offset += count
	}
	for b := 1; b < n; b++ {
		if idom[b] < 0 {
			return bad("missing dominator")
		}
		tree[idom[b]] = append(tree[idom[b]], b)
	}
	clear(next)
	stack = append(stack, 0)
	clock := 1
	c.Enter[0] = clock
	for len(stack) > 0 {
		b := stack[len(stack)-1]
		if next[b] < len(tree[b]) {
			t := tree[b][next[b]]
			next[b]++
			clock++
			c.Enter[t] = clock
			stack = append(stack, t)
		} else {
			c.Leave[b] = clock
			stack = stack[:len(stack)-1]
		}
	}

	return c, nil
}
func validFloatLiteral(s string) bool {
	if len(s) == 18 && strings.HasPrefix(s, "0x") {
		_, e := strconv.ParseUint(s[2:], 16, 64)
		return e == nil
	}
	// LLVM decimal constants require a decimal point, including exponent forms.
	if !strings.Contains(s, ".") {
		return false
	}
	for _, c := range s {
		if !strings.ContainsRune("0123456789.eE+-", c) {
			return false
		}
	}
	_, e := strconv.ParseFloat(s, 64)
	return e == nil
}

// Every cycle must intersect an explicit poll block. This rejects unbounded
// uncooperative loops even in malformed, irreducible CFGs.
func (f *Function) verifyPollCycles() bool {
	// ControlFlow already rejected branches into entry. One block has no cycle.
	return (len(f.Blocks) == 1 && len(f.Blocks[0].End.Targets) == 0) || f.pollCycles(false)
}

// Only executable managed bodies emit a guaranteed post-scalar-call poll.
// Reject removal whenever the residual graph contains any unpolled cycle.
func (f *Function) pollCycles(coalesce bool) bool {
	n := len(f.Blocks)
	poll := make([]bool, n)
	indegree := make([]int, n)
	remaining := 0
	for b, block := range f.Blocks {
		for _, in := range block.Instructions {
			if (in.Op == Poll && (!coalesce || in.Literal != "loop")) || (coalesce && in.Op == Call && ScalarType(in.Type())) {
				poll[b] = true
				break
			}
		}
		if !poll[b] {
			remaining++
		}
	}
	for b, block := range f.Blocks {
		if !poll[b] {
			for _, t := range block.End.Targets {
				if !poll[t] {
					indegree[t]++
				}
			}
		}
	}
	q := make([]int, 0, n)
	for b := 0; b < n; b++ {
		if !poll[b] && indegree[b] == 0 {
			q = append(q, b)
		}
	}
	for head := 0; head < len(q); head++ {
		b := q[head]
		remaining--
		for _, t := range f.Blocks[b].End.Targets {
			if !poll[t] {
				indegree[t]--
				if indegree[t] == 0 {
					q = append(q, t)
				}
			}
		}
	}
	return remaining == 0
}

// Managed parameters are rooted before the first instruction, and every
// newly defined managed value is rooted immediately. A managed phi, mutable
// managed slot, or unrooted allocation is not legal in this preview.
func (f *Function) verifyRoots() bool {
	entry := f.Blocks[0].Instructions
	at := 0
	match := func(in Instruction, v ValueID) bool { return in.Op == Root && len(in.Args) == 1 && in.Args[0] == v }
	for i := 0; i < f.ParamCount(); i++ {
		t := f.Param(i)
		if ManagedType(t) {
			if at >= len(entry) || !match(entry[at], ValueID(i)) {
				return false
			}
			at++
		}
	}
	for bi, b := range f.Blocks {
		for ii, in := range b.Instructions {
			if in.Op == Root {
				if bi == 0 && ii < at {
					continue
				}
				if ii == 0 || !ManagedType(b.Instructions[ii-1].Type()) || !match(in, b.Instructions[ii-1].ID) {
					return false
				}
			}
			if ManagedType(in.Type()) {
				if ii+1 >= len(b.Instructions) || !match(b.Instructions[ii+1], in.ID) {
					return false
				}
			}
		}
	}
	return true
}

// Verify all definitions before checking uses. Phi operands are uses on
// predecessor edges. Stack loads require a dominating initialized store;
// deliberately conservative when stores on disjoint paths would need merging.
func (f *Function) Verify() (map[ValueID]int, error) {
	return f.verify(true)
}

// VerifyFast performs the same validation without allocating unused use counts.
func (f *Function) VerifyFast() error {
	_, err := f.verify(false)
	return err
}

// A verifier lease is exclusive to one invocation. No graph references
// survive its return to the pool, and large outlier buffers are discarded.
type verifyDefinition struct {
	typ          instructionType
	block, index int
}
type verifierWorkspace struct {
	defs    []verifyDefinition
	phiSeen []int
}

var verifierWorkspaces = sync.Pool{New: func() any { return new(verifierWorkspace) }}

func acquireVerifierWorkspace(definitions, blocks int) *verifierWorkspace {
	w := verifierWorkspaces.Get().(*verifierWorkspace)
	if cap(w.defs) < definitions {
		w.defs = make([]verifyDefinition, definitions)
	} else {
		w.defs = w.defs[:definitions]
	}
	if cap(w.phiSeen) < blocks {
		w.phiSeen = make([]int, blocks)
	} else {
		w.phiSeen = w.phiSeen[:blocks]
	}
	return w
}
func releaseVerifierWorkspace(w *verifierWorkspace) {
	clear(w.defs)
	clear(w.phiSeen)
	const maxRetained = 16384
	if cap(w.defs) > maxRetained {
		w.defs = nil
	}
	if cap(w.phiSeen) > maxRetained {
		w.phiSeen = nil
	}
	verifierWorkspaces.Put(w)
}

func (f *Function) verify(countUses bool) (map[ValueID]int, error) {
	bad := func(msg string) (map[ValueID]int, error) { return nil, fmt.Errorf("TJ IR %s: %s", f.Name, msg) }
	if !f.validValueType(f.Result()) || f.Next < ValueID(f.ParamCount()) {
		return bad("invalid signature")
	}
	cfg, err := f.ControlFlow()
	if err != nil {
		return nil, err
	}
	if !f.verifyPollCycles() {
		return bad("cycle without safepoint")
	}
	if !f.verifyRoots() {
		return bad("missing or misplaced managed root")
	}
	actual := f.ParamCount()
	for _, b := range f.Blocks {
		actual += len(b.Instructions)
	}
	if actual != int(f.Next) {
		return bad("missing definition")
	}
	type def = verifyDefinition
	workspace := acquireVerifierWorkspace(actual, len(f.Blocks))
	defer releaseVerifierWorkspace(workspace)
	defs := workspace.defs
	var uses map[ValueID]int
	if countUses {
		uses = make(map[ValueID]int)
	}
	var stores map[ValueID][]def
	nativeOutputs := false
	for i := 0; i < f.ParamCount(); i++ {
		t := f.Param(i)
		if NativeAggregateOutputElem(t) != "" {
			nativeOutputs = true
		}
		if !f.validValueType(t) && !(nativeAggregateSymbol(f.Name) && f.validValueType(NativeAggregateOutputElem(t)) && ScalarType(f.Result())) {
			return bad("invalid parameter type")
		}
		defs[ValueID(i)] = def{instructionType{f.Signature.types, f.Signature.paramIDs[i]}, -1, -1}
	}
	for bi, b := range f.Blocks {
		for ii, in := range b.Instructions {
			if in.ID < 0 || in.ID >= f.Next || defs[in.ID].typ.id != 0 {
				return bad("invalid or duplicate definition")
			}
			if in.Type() == "" {
				return bad("invalid instruction type")
			}
			defs[in.ID] = def{in.typeRef, bi, ii}
			if (in.Op == Store || in.Op == RootStore) && len(in.Args) == 2 {
				if stores == nil {
					stores = make(map[ValueID][]def)
				}
				stores[in.Args[0]] = append(stores[in.Args[0]], def{instructionType{}, bi, ii})
			}
		}
	}

	dominates := func(d def, b, i int) bool {
		return d.block < 0 || d.block == b && d.index < i || d.block != b && cfg.Enter[d.block] <= cfg.Enter[b] && cfg.Leave[b] <= cfg.Leave[d.block]
	}
	typAt := func(v ValueID, b, i int) Type {
		if v < 0 || v >= f.Next {
			return ""
		}
		d := defs[v]
		if d.typ.id == 0 || !dominates(d, b, i) {
			return ""
		}
		return d.typ.arena.names[d.typ.id]
	}
	var operandScratch []Type
	phiSeen := workspace.phiSeen
	phiEpoch := 0
	for bi, b := range f.Blocks {
		nonPhi := false
		for ii, in := range b.Instructions {
			if in.Op == Phi {
				if nonPhi || bi == 0 || !ScalarType(in.Type()) || in.Literal != "" || len(in.Args) != len(cfg.Pred[bi]) || len(in.Incoming) != len(in.Args) {
					return bad("invalid phi placement or arity")
				}
				phiEpoch += 2
				for _, p := range cfg.Pred[bi] {
					phiSeen[p] = phiEpoch
				}
				for j, p := range in.Incoming {
					if p < 0 || p >= len(f.Blocks) || phiSeen[p] != phiEpoch || typAt(in.Args[j], p, len(f.Blocks[p].Instructions)) != in.Type() {
						return bad("invalid phi edge or operand")
					}
					phiSeen[p] = phiEpoch + 1
					if countUses {
						uses[in.Args[j]]++
					}
				}
				continue
			}
			nonPhi = true
			if len(in.Incoming) != 0 {
				return bad("unexpected phi edges")
			}
			if cap(operandScratch) < len(in.Args) {
				operandScratch = make([]Type, len(in.Args))
			}
			args := operandScratch[:len(in.Args)]
			for i, v := range in.Args {
				args[i] = typAt(v, bi, ii)
				if nativeOutputs && v < ValueID(f.ParamCount()) && NativeAggregateOutputElem(args[i]) != "" && (i != 0 || (RootSlotElem(args[i]) != "" && in.Op != RootStore) || (NativeOutputElem(args[i]) != "" && in.Op != Store)) {
					return bad("native output slot must be write-only")
				}
				if args[i] == "" || args[i] == Void {
					return bad("undefined or nondominating operand")
				}
				if countUses {
					uses[v]++
				}
			}
			switch in.Op {
			case Const:
				if len(args) != 0 {
					return bad("constant operands")
				}
				switch in.Type() {
				case Int:
					v, e := strconv.ParseInt(in.Literal, 10, 64)
					if e != nil || strconv.FormatInt(v, 10) != in.Literal {
						return bad("invalid integer constant")
					}
				case Bool:
					if in.Literal != "0" && in.Literal != "1" {
						return bad("invalid boolean constant")
					}
				case Float:
					if !validFloatLiteral(in.Literal) {
						return bad("invalid float constant")
					}
				default:
					if FixedWidth(in.Type()) == 0 || !validFixedConst(in.Type(), in.Literal) {
						return bad("invalid constant type")
					}
				}
			case Alloca:
				if bi != 0 || SlotType(in.Type()) == "" || len(args) != 0 || in.Literal != "" {
					return bad("invalid scalar stack allocation")
				}
			case RootClear:
				if len(args) != 1 || !ManagedType(args[0]) || in.Type() != Void || in.Literal != "" || !f.rootCanClear(in.Args[0], bi, ii) {
					return bad("invalid or live root clear")
				}
			case RootSlot:
				if bi != 0 || !f.validValueType(RootSlotElem(in.Type())) || len(args) != 0 || in.Literal != "" {
					return bad("invalid traced stack slot")
				}
			case RootStore:
				if len(args) != 2 || RootSlotElem(args[0]) == "" || RootSlotElem(args[0]) != args[1] || in.Type() != Void || in.Literal != "" {
					return bad("invalid traced stack store")
				}
			case RootLoad:
				if len(args) != 1 || RootSlotElem(args[0]) == "" || RootSlotElem(args[0]) != in.Type() || in.Literal != "" {
					return bad("invalid traced stack load")
				}
				init := false
				for _, d := range stores[in.Args[0]] {
					if dominates(d, bi, ii) {
						init = true
						break
					}
				}
				if !init {
					return bad("uninitialized traced stack load")
				}
			case StackArrayNew:
				elem, n := StackArrayParts(in.Type())
				if bi != 0 || elem == "" || len(args) != n || in.Literal != "" {
					return bad("invalid private stack array allocation")
				}
				for _, t := range args {
					if t != elem {
						return bad("invalid private stack array element")
					}
				}
			case StackArrayRead:
				if len(args) != 2 || args[1] != Int || in.Literal != "" {
					return bad("invalid private stack array read")
				}
				elem, _ := StackArrayParts(args[0])
				if elem == "" || in.Type() != elem {
					return bad("invalid private stack array result")
				}
			case StackArrayWrite:
				if len(args) != 3 || args[1] != Int || in.Type() != Void || in.Literal != "" {
					return bad("invalid private stack array write")
				}
				elem, _ := StackArrayParts(args[0])
				if elem == "" || args[2] != elem {
					return bad("invalid private stack array store")
				}

			case Load:
				if len(args) != 1 || SlotType(args[0]) != in.Type() || !ScalarType(in.Type()) || in.Literal != "" {
					return bad("invalid scalar load")
				}
				init := false
				for _, d := range stores[in.Args[0]] {
					if dominates(d, bi, ii) {
						init = true
						break
					}
				}
				if !init {
					return bad("uninitialized scalar load")
				}
			case Store:
				if len(args) != 2 || SlotType(args[0]) != args[1] || !ScalarType(args[1]) || in.Type() != Void || in.Literal != "" {
					return bad("invalid scalar store")
				}
			case Poll:
				if len(args) != 0 || in.Type() != Void || (in.Literal != "" && in.Literal != "loop") {
					return bad("invalid safepoint")
				}
			case Root:
				if len(args) != 1 || !ManagedType(args[0]) || in.Type() != Void || in.Literal != "" {
					return bad("invalid managed root")
				}
			case Box:
				if len(args) != 1 || !ScalarType(args[0]) || BoxElem(in.Type()) != args[0] || in.Literal != "" {
					return bad("invalid scalar box")
				}
			case StringNew:
				if in.Type() != String || len(args) != 0 || len(in.Literal) > 65536 {
					return bad("invalid string literal")
				}
			case ArrayNew:
				elem := ArrayElem(in.Type())
				if !f.validValueType(in.Type()) || elem == "" || (in.Literal != "" && (in.Literal != "raw" || !ScalarType(elem))) || len(args) > 256 {
					return bad("invalid array allocation")
				}
				want := StorageType(elem)
				if in.Literal == "raw" {
					want = elem
				}
				for _, t := range args {
					if t != want {
						return bad("invalid array element")
					}
				}
			case Null:
				if (in.Type() != NullBox && !(ManagedType(in.Type()) && f.validValueType(in.Type()))) || len(args) != 0 || in.Literal != "" {
					return bad("invalid null box")
				}
			case ClassInit, MethodCall:
				if len(args) < 1 || ObjectName(args[0]) == "" {
					return bad("invalid method receiver")
				}
				schema, ok := f.Objects[args[0]]
				if !ok || schema.Constructible {
					return bad("invalid method receiver")
				}
				method := schema.Init
				if in.Op == ClassInit {
					if !schema.ClassConstructible || in.Type() != Void || in.Literal != "" || method.Result() != Void {
						return bad("invalid class initializer")
					}
				} else {
					method, ok = schema.Methods[in.Literal]
					if !ok || !ValidSymbol(in.Literal) || !f.validValueType(in.Type()) || method.Result() != in.Type() {
						return bad("invalid method signature")
					}
				}
				if !ValidSymbol(method.Symbol) || len(args) != 1+method.ParamCount() {
					return bad("invalid method arguments")
				}
				for i, t := range method.Params() {
					if !f.validValueType(t) || args[i+1] != t {
						return bad("invalid method argument type")
					}
				}
			case ObjectNew, ScalarObjectNew, ClassNew:
				schema, ok := f.Objects[in.Type()]
				if !ok || (in.Op != ClassNew && !schema.Constructible) || (in.Op == ClassNew && (schema.Constructible || !schema.ClassConstructible)) || ObjectName(in.Type()) == "" || in.Literal != "" || len(args) != len(schema.Fields) || len(args) > 256 {
					return bad("invalid object allocation")
				}
				last := ""
				hasScalar := false
				for i, field := range schema.Fields {
					want := StorageType(field.Type)
					if in.Op == ScalarObjectNew && ScalarType(field.Type) {
						want = field.Type
						hasScalar = true
					}
					if in.Op == ClassNew {
						want = NullBox
					}
					if !ValidSymbol(field.Name) || field.Name <= last || (in.Op != ClassNew && !f.validValueType(field.Type)) || want == "" || args[i] != want {
						return bad("invalid object field")
					}
					last = field.Name
				}
				if in.Op == ScalarObjectNew && !hasScalar {
					return bad("scalar constructor requires a scalar field")
				}
			case FieldRead:
				if len(args) != 1 || !ValidSymbol(in.Literal) || !f.validValueType(in.Type()) || f.FieldType(args[0], in.Literal) != in.Type() {
					return bad("invalid typed field read")
				}
			case ScalarFieldWrite:
				if len(args) != 2 || !ValidSymbol(in.Literal) || in.Type() != Void || !ScalarType(args[1]) || f.FieldType(args[0], in.Literal) != args[1] {
					return bad("invalid scalar field write")
				}
			case FieldWrite:
				if len(args) != 2 || !ValidSymbol(in.Literal) || in.Type() != Void || !f.validValueType(f.FieldType(args[0], in.Literal)) || StorageType(f.FieldType(args[0], in.Literal)) != args[1] {
					return bad("invalid typed field write")
				}
			case MapWrite, ArrayWrite:
				if len(args) != 3 || in.Type() != Void || (in.Literal != "" && (in.Op != ArrayWrite || in.Literal != "raw")) {
					return bad("invalid indexed write")
				}
				elem, key := ArrayElem(args[0]), Int
				if in.Op == MapWrite {
					elem, key = MapElem(args[0]), MapKey(args[0])
				}
				wantKey, wantElem := StorageType(key), StorageType(elem)
				if in.Literal == "raw" {
					if !ScalarType(elem) && !ManagedType(elem) {
						return bad("invalid raw array element")
					}
					wantKey, wantElem = key, elem
				}
				if !f.validValueType(elem) || args[1] != wantKey || args[2] != wantElem {
					return bad("invalid typed indexed write")
				}
			case MapNew:
				elem, key := MapElem(in.Type()), MapKey(in.Type())
				if !f.validValueType(in.Type()) || elem == "" || in.Literal != "" || len(args) > 256 || len(args)%2 != 0 {
					return bad("invalid map allocation")
				}
				for i, t := range args {
					want := StorageType(elem)
					if i%2 == 0 {
						want = StorageType(key)
					}
					if t != want {
						return bad("invalid map pair")
					}
				}
			case MapRead, ArrayRead:
				if len(args) != 2 || (in.Literal != "" && (in.Op != ArrayRead || in.Literal != "raw")) || !f.validValueType(in.Type()) {
					return bad("invalid typed index read")
				}
				elem, key := SequenceElem(args[0]), Int
				if in.Op == MapRead {
					elem, key = MapElem(args[0]), MapKey(args[0])
				}
				wantKey := StorageType(key)
				if in.Literal == "raw" {
					if (!ScalarType(elem) && !ManagedType(elem)) || !RawIndexable(args[0], elem) {
						return bad("invalid raw array read")
					}
					wantKey = key
				}
				if elem != in.Type() || args[1] != wantKey {
					return bad("invalid typed index read")
				}
			case Call:
				sig, ok := f.Signatures[in.Literal]
				if !ok || !ValidSymbol(in.Literal) || sig.Result() != in.Type() || !f.validValueType(in.Type()) || sig.ParamCount() != len(args) {
					return bad("unknown or mismatched direct call")
				}
				for i, t := range args {
					if t != sig.Param(i) || (!f.validValueType(t) && !(nativeAggregateSymbol(in.Literal) && f.validValueType(NativeAggregateOutputElem(t)) && ScalarType(sig.Result()))) {
						return bad("call argument type")
					}
					if NativeAggregateOutputElem(t) != "" {
						d := defs[in.Args[i]]
						op := Alloca
						if RootSlotElem(t) != "" {
							op = RootSlot
						}
						if d.block != 0 || d.index < 0 || f.Blocks[0].Instructions[d.index].Op != op {
							return bad("nonlocal native output slot")
						}
						for j := 0; j < i; j++ {
							if in.Args[j] == in.Args[i] {
								return bad("aliased native output slot")
							}
						}
					}
				}
			case FFIHandler:
				sig, ok := f.Signatures[in.Literal]
				if !ok || !ValidSymbol(in.Literal) || len(args) != 0 || sig.ParamCount() != 1 || sig.Param(0) != ArrayType(Any) || sig.Result() != Any || in.Type() != Any {
					return bad("invalid FFI handler")
				}
			case TaskSpawn:
				sig, ok := f.Signatures[in.Literal]
				if !ok || !ValidSymbol(in.Literal) || len(args) != 1 || sig.ParamCount() != 1 || sig.Result() != Int || StorageType(sig.Param(0)) != args[0] || in.Type() != Task {
					return bad("invalid task worker/argument")
				}
			case TypeCast:
				if len(args) != 2 || !ManagedType(args[0]) || args[1] != String {
					return bad("invalid dynamic cast operands")
				}
				d := defs[in.Args[1]]
				if d.block < 0 {
					return bad("dynamic cast requires literal")
				}
				lit := f.Blocks[d.block].Instructions[d.index]
				if lit.Op != StringNew {
					return bad("dynamic cast requires literal")
				}
				t := RuntimeType(lit.Literal)
				if t == "" {
					t = ObjectType(lit.Literal)
				}
				if !f.validValueType(t) || t == Any || t == Unit || ArrayElem(t) != "" || MapElem(t) != "" || StorageType(t) != in.Type() {
					return bad("invalid dynamic cast target")
				}
			case ErrorPending:
				if len(args) != 0 || in.Type() != Bool || in.Literal != "" {
					return bad("invalid pending error check")
				}
			case TakeError:
				if len(args) != 0 || in.Type() != Any || in.Literal != "" {
					return bad("invalid take error")
				}
			case RaiseError:
				if len(args) != 1 || !ManagedType(args[0]) || in.Type() != Unit || in.Literal != "" {
					return bad("invalid raise error")
				}
			case RawPacked:
				if !VerifyRawPacked(in.Literal, in.Type(), args) {
					return bad("invalid packed ABI operation")
				}
			case DynamicEq:
				if len(args) != 2 || !ManagedType(args[0]) || !ManagedType(args[1]) || in.Type() != BoxType(Bool) || (in.Literal != "==" && in.Literal != "!=") {
					return bad("invalid dynamic equality")
				}
			case StringBinary:
				if len(args) != 2 || args[0] != String || args[1] != String || in.Type() != StringBinaryType(in.Literal) || in.Type() == "" {
					return bad("invalid string operator")
				}
			case RuntimeCall:
				if !VerifyRuntimeCall(in.Literal, in.Type(), args) {
					return bad("invalid runtime ABI call")
				}
			case Unbox:
				if len(args) != 1 || !ScalarType(in.Type()) || FixedWidth(in.Type()) > 0 || (args[0] != BoxType(in.Type()) && args[0] != Any) || in.Literal != "" {
					return bad("invalid unbox")
				}
			case Widen:
				if len(args) != 1 || !ManagedType(args[0]) || (in.Type() != Any && !CanUpcast(f.Objects, args[0], in.Type())) || in.Literal != "" {
					return bad("invalid managed widening")
				}
			case IntegerCast:
				if len(args) != 1 || IntegerWidth(args[0]) == 0 || IntegerWidth(in.Type()) == 0 || (FixedWidth(args[0]) == 0 && FixedWidth(in.Type()) == 0) || in.Literal != "" {
					return bad("invalid integer cast")
				}
			case FixedBinary:
				if len(args) != 2 || FixedWidth(args[0]) == 0 || args[0] != args[1] || !FixedOperator(in.Literal) {
					return bad("invalid fixed-width integer operands")
				}
				want := args[0]
				if FixedCompare(in.Literal) {
					want = Bool
				}
				if in.Type() != want {
					return bad("invalid fixed-width integer result")
				}
			case FixedText:
				if len(args) != 1 || FixedWidth(args[0]) == 0 || in.Type() != String || in.Literal != "" {
					return bad("invalid fixed-width integer text")
				}
			case IntToFloat:
				if len(args) != 1 || args[0] != Int || in.Type() != Float || in.Literal != "" {
					return bad("invalid integer-to-float conversion")
				}
			case Neg, Not:
				if len(args) != 1 || args[0] != in.Type() || in.Literal != "" || (in.Op == Neg && in.Type() != Int && in.Type() != Float) || (in.Op == Not && in.Type() != Bool) {
					return bad("invalid unary operand")
				}
			default:
				if len(args) != 2 || in.Literal != "" || !ScalarType(args[0]) || FixedWidth(args[0]) > 0 || args[0] != args[1] {
					return bad("invalid binary operands")
				}
				t := args[0]
				if IsCompare(in.Op) {
					if in.Type() != Bool || (t == Bool && in.Op != Eq && in.Op != Ne) {
						return bad("comparison result type")
					}
				} else if IsBitwise(in.Op) {
					if t != Int || in.Type() != Int {
						return bad("invalid integer bitwise operand")
					}
				} else if (in.Op != Add && in.Op != Sub && in.Op != Mul && in.Op != Div && in.Op != Rem) || (t != Int && t != Float) || (in.Op == Rem && t != Int) || in.Type() != t {
					return bad("unsupported opcode or result type")
				}
			}
		}
		switch b.End.Kind {
		case "raise":
			if nativeOutputs {
				return bad("native output clone cannot raise")
			}
			n := len(b.Instructions)
			if n < 2 || b.Instructions[n-2].Op != RaiseError || b.Instructions[n-2].ID != b.End.Value || b.Instructions[n-1].Op != Root || len(b.Instructions[n-1].Args) != 1 || b.Instructions[n-1].Args[0] != b.End.Value {
				return bad("invalid exception return")
			}
			if countUses {
				uses[b.End.Value]++
			}
		case "ret":
			if nativeOutputs {
				for i := 0; i < f.ParamCount(); i++ {
					t := f.Param(i)
					if NativeAggregateOutputElem(t) == "" {
						continue
					}
					init := false
					for _, d := range stores[ValueID(i)] {
						if dominates(d, bi, len(b.Instructions)) {
							init = true
							break
						}
					}
					if !init {
						return bad("unwritten native output slot")
					}
				}
			}
			if typAt(b.End.Value, bi, len(b.Instructions)) != f.Result() {
				return bad("invalid return")
			}
			if countUses {
				uses[b.End.Value]++
			}
		case "cond":
			if typAt(b.End.Value, bi, len(b.Instructions)) != Bool {
				return bad("invalid condition")
			}
			if countUses {
				uses[b.End.Value]++
			}
		}
	}
	return uses, nil
}

func ValidSymbol(name string) bool {
	if name == "" {
		return false
	}
	for i, c := range []byte(name) {
		if !(c == '_' || c >= 'a' && c <= 'z' || c >= 'A' && c <= 'Z' || i > 0 && c >= '0' && c <= '9') {
			return false
		}
	}
	return true
}

// Definition/use locations are explicit, independent of emitted value names.
// Instruction -1 denotes a parameter (Block -1) or terminator (Block >= 0).
type Site struct{ Block, Instruction, Operand int }
type Index struct {
	Definitions map[ValueID]Site
	Uses        map[ValueID][]Site
	Calls       []string
}

func (f *Function) BuildIndex() (Index, error) {
	if err := f.VerifyFast(); err != nil {
		return Index{}, err
	}
	x := Index{Definitions: map[ValueID]Site{}, Uses: map[ValueID][]Site{}}
	for i := range f.Params() {
		x.Definitions[ValueID(i)] = Site{-1, -1, i}
	}
	seen := map[string]bool{}
	for bi, b := range f.Blocks {
		for ii, in := range b.Instructions {
			x.Definitions[in.ID] = Site{bi, ii, -1}
			for oi, arg := range in.Args {
				site := Site{bi, ii, oi}
				if in.Op == Phi {
					site.Block = in.Incoming[oi]
					site.Instruction = -1
				}
				x.Uses[arg] = append(x.Uses[arg], site)
			}
			if in.Op == Call && !seen[in.Literal] {
				seen[in.Literal] = true
				x.Calls = append(x.Calls, in.Literal)
			}
		}
		if b.End.Kind != "br" {
			x.Uses[b.End.Value] = append(x.Uses[b.End.Value], Site{bi, -1, 0})
		}
	}
	return x, nil
}

// LowerBody verifies the structured representation before emitting any text.
func (f *Function) HasManagedRoots() bool {
	for _, b := range f.Blocks {
		for _, in := range b.Instructions {
			if in.Op == Root || in.Op == RootSlot {
				return true
			}
		}
	}
	return false
}
func (f *Function) LowerBody() (string, error)           { return f.lower(false) }
func (f *Function) LowerExecutableBody() (string, error) { return f.lower(true) }
func (f *Function) lower(executable bool) (string, error) {
	body, err := f.lowerTarget(executable, false)
	if err != nil {
		return "", err
	}
	return body.String(), nil
}
func (f *Function) LowerRetainedBody() (*TargetBody, error) { return f.lowerTarget(true, true) }

// A scalar box can be omitted only when its sole semantic use is a struct
// constructor or typed field write. Keep every existing poll and root slot;
// emit null for the omitted scalar's mirror. Reject all other uses, including
// calls, widening, root-slot stores, phi nodes and return values.
func (f *Function) directFieldBoxes() map[ValueID]ValueID {
	sources := map[ValueID]ValueID{}
	uses := map[ValueID]int{}
	for _, b := range f.Blocks {
		for _, in := range b.Instructions {
			if in.Op == Box && ScalarType(BoxElem(in.Type())) {
				sources[in.ID] = in.Args[0]
			}
		}
	}
	for _, b := range f.Blocks {
		for _, in := range b.Instructions {
			for i, arg := range in.Args {
				if _, ok := sources[arg]; !ok {
					continue
				}
				if in.Op == Root || in.Op == RootClear {
					continue
				}
				if in.Op == ObjectNew || (in.Op == FieldWrite && i == 1) {
					uses[arg]++
				} else {
					delete(sources, arg)
				}
			}
		}
		if b.End.Kind != "br" {
			delete(sources, b.End.Value)
		}
	}
	for id := range sources {
		if uses[id] != 1 {
			delete(sources, id)
		}
	}
	return sources
}

// Follow only identity-preserving widening. An escape through any alias
// rejects the entire box, including aliases discovered before the escape.
func (f *Function) integerBoxForwards() map[ValueID]ValueID {
	sources := map[ValueID]ValueID{}
	origins := map[ValueID]ValueID{}
	for _, b := range f.Blocks {
		for _, in := range b.Instructions {
			if in.Op == Box && BoxElem(in.Type()) == Int && len(in.Args) == 1 {
				sources[in.ID], origins[in.ID] = in.Args[0], in.ID
			}
		}
	}
	if len(sources) == 0 {
		return nil
	}
	for round := 0; round < 8; round++ {
		changed := false
		for _, b := range f.Blocks {
			for _, in := range b.Instructions {
				if in.Op != Widen || in.Type() != Any || len(in.Args) != 1 {
					continue
				}
				if src, ok := sources[in.Args[0]]; ok {
					if _, exists := sources[in.ID]; !exists {
						sources[in.ID], origins[in.ID] = src, origins[in.Args[0]]
						changed = true
					}
				}
			}
		}
		if !changed {
			break
		}
	}
	invalid, used := map[ValueID]bool{}, map[ValueID]bool{}
	for _, b := range f.Blocks {
		for _, in := range b.Instructions {
			for i, arg := range in.Args {
				origin, ok := origins[arg]
				if !ok {
					continue
				}
				switch {
				case (in.Op == Root || in.Op == RootClear) && i == 0:
				case in.Op == Widen && i == 0 && in.Type() == Any && origins[in.ID] == origin:
				case in.Op == Unbox && i == 0 && in.Type() == Int:
					used[origin] = true
				case in.Op == RuntimeCall && in.Literal == "bytearray" && len(in.Args) == 1 && i == 0:
					used[origin] = true
				default:
					invalid[origin] = true
				}
			}
		}
		if b.End.Kind != "br" {
			if origin, ok := origins[b.End.Value]; ok {
				invalid[origin] = true
			}
		}
	}
	for id, origin := range origins {
		if invalid[origin] || !used[origin] {
			delete(sources, id)
		}
	}
	return sources
}

// Remove physical slots used exclusively by forwarded integer boxes. The
// checked layout may share slots, so retain every slot used by another root.
func (f *Function) omitIntegerRootSlots(slots []int, count int, forwards map[ValueID]ValueID) ([]int, int) {
	if len(forwards) == 0 {
		return slots, count
	}
	used := make([]bool, count)
	index := 0
	for _, b := range f.Blocks {
		for _, in := range b.Instructions {
			if in.Op != Root && in.Op != RootSlot {
				continue
			}
			_, omitted := ValueID(0), false
			if in.Op == Root {
				_, omitted = forwards[in.Args[0]]
			}
			if !omitted {
				used[slots[index]] = true
			}
			index++
		}
	}
	remap := make([]int, count)
	next := 0
	for i, keep := range used {
		if keep {
			remap[i] = next
			next++
		}
	}
	out := make([]int, len(slots))
	for i, slot := range slots {
		out[i] = -1
		if used[slot] {
			out[i] = remap[slot]
		}
	}
	return out, next
}

func (f *Function) lowerTarget(executable, retained bool) (*TargetBody, error) {
	if err := f.VerifyFast(); err != nil {
		return nil, err
	}
	names := make([]string, f.Next)
	types := make([]Type, f.Next)
	for i := range f.Params() {
		names[ValueID(i)] = fmt.Sprintf("%%arg%d", i)
		types[ValueID(i)] = f.Param(i)
	}
	// Allocate names before rendering, including loop-carried phi operands.
	for _, b := range f.Blocks {
		for _, in := range b.Instructions {
			types[in.ID] = in.Type()
			if in.Op == Const {
				names[in.ID] = in.Literal
			} else {
				names[in.ID] = fmt.Sprintf("%%sir.v%d", in.ID)
			}
		}
	}
	var intForwards map[ValueID]ValueID
	if retained && knob.CompilerIntBoxForward.Get() == "1" {
		intForwards = f.integerBoxForwards()
	}
	var direct map[ValueID]ValueID
	if retained && knob.CompilerDirectFields.Get() == "1" {
		direct = f.directFieldBoxes()
	}
	directObject := func(in Instruction) bool {
		if in.Op == ScalarObjectNew {
			return true
		}
		if in.Op != ObjectNew {
			return false
		}
		for _, a := range in.Args {
			if _, ok := direct[a]; ok {
				return true
			}
		}
		return false
	}
	coalesceLoopPolls := executable && f.HasManagedRoots() && knob.CompilerCoalescePolls.Get() != "0" && f.pollCycles(true)
	out := &TargetBody{Retained: retained}
	// Allocate name buffers once in the entry block, even for loop operations.
	cstring := func(name, value string) {
		out.Emit(canonicalAlloca, name, targetArray(len(value)+1, "i8"))
		out.Emit(canonicalStringStore, targetArray(len(value)+1, "i8"), value, name)
	}
	roots := 0
	leaf := true
	hasPoll := false
	onlyPoll := true
	for _, b := range f.Blocks {
		for _, in := range b.Instructions {
			switch in.Op {
			case Root, RootSlot:
				roots++
				leaf = false
				onlyPoll = false
			case Poll:
				leaf = false
				hasPoll = true
			case FixedText, TypeCast, ErrorPending, TakeError, RaiseError, RawPacked, StringBinary, DynamicEq, TaskSpawn, FFIHandler, RuntimeCall, Unbox, Widen, Call, Box, ArrayNew, ArrayRead, MapNew, MapRead, ObjectNew, ScalarObjectNew, FieldRead, FieldWrite, ScalarFieldWrite, MapWrite, ArrayWrite, Null, ClassNew, ClassInit, MethodCall, StringNew:
				leaf = false
				onlyPoll = false
			}
		}
	}
	scalarPollLeaf := false
	if retained {
		leaf = leaf && f.targetScalarLeaf()
		scalarPollLeaf = executable && !leaf && hasPoll && onlyPoll && f.targetScalarLeafAllowPoll(true)
	}
	out.ScalarPollLeaf = scalarPollLeaf
	physicalRoots, compactRoots := f.checkedRootSlotLayout(roots)
	omittedRoots := intForwards
	if retained && knob.CompilerRootAliasElision.Get() == "1" {
		aliases := f.redundantWidenRoots(intForwards)
		omittedRoots = make(map[ValueID]ValueID, len(intForwards)+len(aliases))
		for id, src := range intForwards {
			omittedRoots[id] = src
		}
		for id, src := range aliases {
			omittedRoots[id] = src
		}
	}
	physicalRoots, compactRoots = f.omitIntegerRootSlots(physicalRoots, compactRoots, omittedRoots)
	if roots > 0 && !executable {
		return nil, fmt.Errorf("managed IR requires executable root lowering")
	}
	scalarPackWords := 0
	if executable {
		out.Emit(canonicalComment, "; TJ structured body")
		if leaf {
			out.Emit(canonicalComment, "; TJ scalar region enter")
		} else {
			n := compactRoots
			if n == 0 {
				n = 1
			}
			out.Emit(canonicalAlloca, "%sir.gc.frame", "[3 x ptr]")
			out.Emit(canonicalAlloca, "%sir.gc.roots", targetArray(n, "ptr"))
			out.Emit(canonicalStore, targetArray(n, "ptr"), "zeroinitializer", "%sir.gc.roots")
			out.Call("", "void", "tj_gc_enter", TargetArg{"ptr", "%sir.gc.frame"}, TargetArg{"ptr", "%sir.gc.roots"}, TargetArg{"i64", fmt.Sprint(compactRoots)})
		}
		for _, b := range f.Blocks {
			for _, in := range b.Instructions {
				switch in.Op {
				case Alloca:
					out.Emit(canonicalAlloca, names[in.ID], string(LLVMType(SlotType(in.Type()))))
				case StackArrayNew:
					if retained {
						elem, count := StackArrayParts(in.Type())
						out.Emit(canonicalAlloca, names[in.ID], targetArray(count+1, elem))
					}
				case ObjectNew, ScalarObjectNew, ClassNew:
					cstring(fmt.Sprintf("%%sir.type.%d", in.ID), ObjectName(in.Type()))
					for i, field := range f.Objects[in.Type()].Fields {
						cstring(fmt.Sprintf("%%sir.field.%d.%d", in.ID, i), field.Name)
					}
					if len(in.Args) > 0 {
						width := 2
						if directObject(in) {
							width = 4
						}
						if in.Op == ScalarObjectNew {
							scalarPackWords = max(scalarPackWords, width*len(in.Args))
						} else {
							out.Emit(canonicalAlloca, targetPack(in.ID), targetArray(width*len(in.Args), "ptr"))
						}
					}
				case StringNew:
					cstring(fmt.Sprintf("%%sir.text.%d", in.ID), in.Literal)
				case FieldRead, FieldWrite, ScalarFieldWrite:
					cstring(fmt.Sprintf("%%sir.field.%d", in.ID), in.Literal)
				case RuntimeCall:
					if RuntimeVariadic(in.Literal) && len(in.Args) > 0 {
						out.Emit(canonicalAlloca, targetPack(in.ID), targetArray(len(in.Args), "ptr"))
					}
				case ArrayNew, MapNew:
					if len(in.Args) > 0 {
						typ := "ptr"
						if in.Literal == "raw" {
							typ = string(ArrayElem(in.Type()))
						}
						out.Emit(canonicalAlloca, targetPack(in.ID), targetArray(len(in.Args), Type(typ)))
					}
				}
			}
		}
		if scalarPackWords > 0 {
			// tj_struct_direct copies every entry synchronously; the scratch
			// address is never published and each site overwrites its payload.
			out.Emit(canonicalAlloca, "%sir.scalar.pack", targetArray(scalarPackWords, "ptr"))
		}
	}
	rootIndex := 0
	rootIndices := map[ValueID]int{}
	for _, b := range f.Blocks {
		for _, in := range b.Instructions {
			if in.Op == Root {
				rootIndices[in.Args[0]] = rootIndex
				rootIndex++
			} else if in.Op == RootSlot {
				rootIndex++
			}
		}
	}
	rootIndex = 0
	privateEdges := f.privateIdenticalEdges()
	for bi, b := range f.Blocks {
		if bi != 0 {
			out.Label(fmt.Sprintf("sir.b%d", bi))
		}
		// A fresh, unexposed aggregate can survive a safepoint without
		// changing identity or its initialized edges. No cross-block facts.
		var fresh Instruction
		haveFresh := false
		for _, in := range b.Instructions {
			redundantField := false
			if haveFresh {
				for j, arg := range in.Args {
					if arg != fresh.ID {
						continue
					}
					if in.Op == Root && j == 0 {
						continue
					}
					if in.Op == FieldWrite && j == 0 && in.Args[1] != fresh.ID {
						for k, field := range f.Objects[fresh.Type()].Fields {
							if field.Name == in.Literal && fresh.Args[k] == in.Args[1] {
								redundantField = true
								break
							}
						}
						if redundantField {
							continue
						}
					}
					haveFresh = false
					redundantField = false
					break
				}
			}
			if in.Op == ObjectNew {
				fresh, haveFresh = in, true
			}
			types[in.ID] = in.Type()
			if in.Op == Const {
				names[in.ID] = in.Literal
				continue
			}
			n := fmt.Sprintf("%%sir.v%d", in.ID)
			names[in.ID] = n
			switch in.Op {
			case Alloca:
				if !executable {
					out.Emit(canonicalAlloca, n, string(LLVMType(SlotType(in.Type()))))
				}
				continue
			case StackArrayNew:
				elem, count := StackArrayParts(in.Type())
				if !retained {
					out.Emit(canonicalAlloca, n, targetArray(count+1, elem))
				}
				for i := 0; i <= count; i++ {
					v := "zeroinitializer"
					if i < count {
						v = names[in.Args[i]]
					}
					slot := fmt.Sprintf("%%sir.stack.%d.%d", in.ID, i)
					out.Emit(canonicalGEP, slot, "inbounds ", targetArray(count+1, elem), n, "i64", "0", "i64", strconv.Itoa(i))
					out.Emit(canonicalStore, string(elem), v, slot)
				}
				continue
			case StackArrayRead, StackArrayWrite:
				elem, count := StackArrayParts(types[in.Args[0]])
				prefix := fmt.Sprintf("%%sir.stack.%d", in.ID)
				index := names[in.Args[1]]
				// A verified fixed-length stack array and an in-range SSA
				// constant need neither an exception check nor a sink slot.
				if i, err := strconv.ParseInt(index, 10, 64); err == nil && i >= 0 && i < int64(count) {
					out.Emit(canonicalGEP, prefix+".ptr", "inbounds ", targetArray(count+1, elem), names[in.Args[0]], "i64", "0", "i64", index)
					if in.Op == StackArrayRead {
						out.Emit(canonicalLoad, n, string(elem), prefix+".ptr")
					} else {
						out.Emit(canonicalStore, string(elem), names[in.Args[2]], prefix+".ptr")
					}
					continue
				}
				out.Call("", "void", "tj_check_array_bounds", TargetArg{"i64", string(index)}, TargetArg{"i64", fmt.Sprint(count)})
				out.Emit(canonicalBinary, prefix+".ok", "icmp ult", "i64", index, strconv.Itoa(count))
				out.Emit(canonicalSelect, prefix+".idx", prefix+".ok", "i64", index, strconv.Itoa(count))
				out.Emit(canonicalGEP, prefix+".ptr", "inbounds ", targetArray(count+1, elem), names[in.Args[0]], "i64", "0", "i64", prefix+".idx")
				if in.Op == StackArrayRead {
					out.Emit(canonicalLoad, n, string(elem), prefix+".ptr")
				} else {
					out.Emit(canonicalSelect, prefix+".val", prefix+".ok", string(elem), names[in.Args[2]], "zeroinitializer")
					out.Emit(canonicalStore, string(elem), prefix+".val", prefix+".ptr")
				}
				continue

			case RootClear:
				if _, omitted := omittedRoots[in.Args[0]]; omitted {
					continue
				}
				out.Emit(canonicalStore, "ptr", "null", targetRoot(rootIndices[in.Args[0]]))
				continue
			case RootSlot:
				out.Emit(canonicalGEP, n, "", "ptr", "%sir.gc.roots", "i64", strconv.Itoa(physicalRoots[rootIndex]))
				rootIndex++
				continue
			case RootLoad:
				out.Emit(canonicalLoad, n, "ptr", names[in.Args[0]])
				continue
			case RootStore:
				out.Emit(canonicalStore, "ptr", names[in.Args[1]], names[in.Args[0]])
				continue
			case Load:
				out.Emit(canonicalLoad, n, string(LLVMType(in.Type())), names[in.Args[0]])
				continue
			case Store:
				out.Emit(canonicalStore, string(LLVMType(types[in.Args[1]])), names[in.Args[1]], names[in.Args[0]])
				continue
			case Phi:
				args := make([]TargetArg, len(in.Args))
				for i, a := range in.Args {
					args[i] = TargetArg{blockLabel(in.Incoming[i]), names[a]}
				}
				out.Phi(n, string(LLVMType(in.Type())), args)
				continue
			case Poll:
				if in.Literal != "loop" || !coalesceLoopPolls {
					out.Call("", "void", "tj_gc_poll")
				}
				continue
			case Root:
				if _, omitted := omittedRoots[in.Args[0]]; omitted {
					rootIndex++
					if in.Args[0] >= ValueID(f.ParamCount()) {
						out.Call("", "void", "tj_gc_poll")
					}
					continue
				}
				out.Emit(canonicalGEP, targetRoot(rootIndex), "", "ptr", "%sir.gc.roots", "i64", strconv.Itoa(physicalRoots[rootIndex]))
				value := names[in.Args[0]]
				if _, ok := direct[in.Args[0]]; ok {
					value = "null"
				}
				if _, ok := intForwards[in.Args[0]]; ok {
					value = "null"
				}
				out.Emit(canonicalStore, "ptr", value, targetRoot(rootIndex))
				rootIndex++
				if in.Args[0] >= ValueID(f.ParamCount()) {
					out.Call("", "void", "tj_gc_poll")
				}
				continue
			case Box:
				if _, ok := intForwards[in.ID]; ok {
					out.Emit(canonicalComment, "; TJ integer box forwarded")
					continue
				}
				if _, ok := direct[in.ID]; ok {
					out.Emit(canonicalComment, "; TJ direct field scalar box omitted")
					continue
				}
				typ := BoxElem(in.Type())
				v := names[in.Args[0]]
				abi := typ
				if typ == Bool {
					out.Emit(canonicalCast, fmt.Sprintf("%%sir.bool.%d", in.ID), "zext", "i1", v, "i32")
					v = fmt.Sprintf("%%sir.bool.%d", in.ID)
					abi = "i32"
				}
				out.Call(string(n), "ptr", fmt.Sprintf("tj_%s", Accessor(typ)), TargetArg{string(abi), string(v)})
				continue
			case TypeCast:
				out.Call(string(n), "ptr", "tj_as_type", TargetArg{"ptr", string(names[in.Args[0]])}, TargetArg{"ptr", string(names[in.Args[1]])})
				continue
			case ErrorPending:
				out.Call(string(n), "i1", "tj_has_error")
				continue
			case TakeError:
				out.Call(string(n), "ptr", "tj_take_error")
				continue
			case FFIHandler:
				out.Call(string(n), "ptr", "tj_ffi_handler", TargetArg{"ptr", fmt.Sprintf("@tj_fn_%s", in.Literal)})
				continue
			case TaskSpawn:
				sig := f.Signatures[in.Literal]
				abi := 2
				switch sig.Param(0) {
				case Int:
					abi = 1
				case Float:
					abi = 3
				case Bool:
					abi = 4
				}
				out.Call(string(n), "ptr", "tj_task_spawn", TargetArg{"ptr", fmt.Sprintf("@tj_fn_%s", in.Literal)}, TargetArg{"ptr", string(names[in.Args[0]])}, TargetArg{"i32", fmt.Sprint(abi)})
				continue
			case RaiseError:
				out.Call(string(n), "ptr", "tj_throw", TargetArg{"ptr", string(names[in.Args[0]])})
				continue
			case RawPacked:
				target, _ := RawPackedSpec(in.Literal)
				args := []TargetArg{}
				if len(in.Args) == 0 {
					out.Call(string(n), string(LLVMType(in.Type())), string(target))
					continue
				}
				args = append(args, TargetArg{"ptr", names[in.Args[0]]})
				for _, a := range in.Args[1:] {
					ty := string(LLVMType(types[a]))
					args = append(args, TargetArg{ty, names[a]})
				}
				out.Call(string(n), string(LLVMType(in.Type())), string(target), args...)
				if ScalarType(in.Type()) {
					out.Call("", "void", "tj_gc_poll")
				}
				continue
			case StringBinary, DynamicEq:
				out.Call(string(n), "ptr", "tj_binary_opcode", TargetArg{"i32", strconv.Itoa(BinaryOpcode(in.Literal))}, TargetArg{"ptr", string(names[in.Args[0]])}, TargetArg{"ptr", string(names[in.Args[1]])})
				continue
			case RuntimeCall:
				if len(in.Args) == 1 && in.Literal == "bytearray" {
					if src, ok := intForwards[in.Args[0]]; ok {
						out.Call(string(n), "ptr", "tj_bytearray_i64", TargetArg{"i64", names[src]})
						continue
					}
				}
				sig, _ := RuntimeSpec(in.Literal)
				args := make([]TargetArg, 0, len(in.Args))
				if RuntimeVariadic(in.Literal) {
					pack := "null"
					if len(in.Args) > 0 {
						pack = fmt.Sprintf("%%sir.pack.%d", in.ID)
						for i, arg := range in.Args {
							out.Emit(canonicalGEP, targetPack(in.ID)+"."+strconv.Itoa(i), "inbounds ", targetArray(len(in.Args), "ptr"), pack, "i32", "0", "i32", strconv.Itoa(i))
							out.Emit(canonicalStore, "ptr", names[arg], targetPack(in.ID)+"."+strconv.Itoa(i))
						}
					}
					args = append(args, TargetArg{"i32", strconv.Itoa(len(in.Args))}, TargetArg{"ptr", pack})
				} else {
					for _, arg := range in.Args {
						args = append(args, TargetArg{"ptr", names[arg]})
					}
				}
				out.Call(string(n), "ptr", string(sig.Symbol), args...)
				continue
			case Unbox:
				if src, ok := intForwards[in.Args[0]]; ok {
					out.Emit(canonicalBinary, n, "add", "i64", names[src], "0")
					out.Call("", "void", "tj_gc_poll")
					continue
				}
				out.Call(string(n), string(in.Type()), fmt.Sprintf("tj_unbox_%s", Accessor(in.Type())), TargetArg{"ptr", string(names[in.Args[0]])})
				out.Call("", "void", "tj_gc_poll")
				continue
			case Widen:
				if _, forwarded := intForwards[in.ID]; forwarded {
					continue
				}
				out.Emit(canonicalSelect, n, "true", "ptr", names[in.Args[0]], "null")
				continue
			case StringNew:
				if strings.ContainsRune(in.Literal, 0) {
					out.Call(string(n), "ptr", "tj_string_n", TargetArg{"ptr", fmt.Sprintf("%%sir.text.%d", in.ID)}, TargetArg{"i64", fmt.Sprint(len(in.Literal))})
				} else {
					out.Call(string(n), "ptr", "tj_string", TargetArg{"ptr", fmt.Sprintf("%%sir.text.%d", in.ID)})
				}
				continue
			case Null:
				out.Call(string(n), "ptr", "tj_null")
				continue
			case ClassInit, MethodCall:
				method := f.Objects[types[in.Args[0]]].Init
				if in.Op == MethodCall {
					method = f.Objects[types[in.Args[0]]].Methods[in.Literal]
				}
				args := []TargetArg{{"ptr", names[in.Args[0]]}}
				for i, t := range method.Params() {
					args = append(args, TargetArg{string(LLVMType(t)), names[in.Args[i+1]]})
				}
				if in.Op == ClassInit {
					out.Call("", "ptr", fmt.Sprintf("tj_method_%s", method.Symbol), args...)
					out.Call("", "void", "tj_gc_poll")
				} else {
					out.Call(string(n), string(LLVMType(in.Type())), fmt.Sprintf("tj_method_%s", method.Symbol), args...)
					if !ManagedType(in.Type()) {
						out.Call("", "void", "tj_gc_poll")
					}
				}
				continue
			case ObjectNew, ScalarObjectNew, ClassNew:
				if directObject(in) {
					pack := targetPack(in.ID)
					words := 4 * len(in.Args)
					if in.Op == ScalarObjectNew {
						pack, words = "%sir.scalar.pack", scalarPackWords
					}
					for i, a := range in.Args {
						src, raw := direct[a]
						if in.Op == ScalarObjectNew && ScalarType(types[a]) {
							src, raw = a, true
						}
						tag := "0"
						ref := names[a]
						scalarType, scalar := "i64", "0"
						if raw {
							ref = "null"
							scalarType = string(types[src])
							scalar = names[src]
							switch types[src] {
							case Int:
								tag = "2"
							case Float:
								tag = "3"
							case Bool:
								tag = "1"
							}
						}
						fieldTypes := []string{"ptr", "ptr", scalarType, "i64"}
						fieldValues := []string{fmt.Sprintf("%%sir.field.%d.%d", in.ID, i), ref, scalar, tag}
						for j, value := range fieldValues {
							idx := 4*i + j
							slot := targetPack(in.ID) + "." + strconv.Itoa(idx)
							out.Emit(canonicalGEP, slot, "inbounds ", targetArray(words, "ptr"), pack, "i32", "0", "i32", strconv.Itoa(idx))
							out.Emit(canonicalStore, fieldTypes[j], value, slot)
						}
					}
					out.Call(string(n), "ptr", "tj_struct_direct", TargetArg{"ptr", fmt.Sprintf("%%sir.type.%d", in.ID)}, TargetArg{"i32", fmt.Sprint(len(in.Args))}, TargetArg{"ptr", pack})
					continue
				}
				pack := "null"
				if len(in.Args) > 0 {
					pack = fmt.Sprintf("%%sir.pack.%d", in.ID)
					for i, arg := range in.Args {
						for j, value := range []string{fmt.Sprintf("%%sir.field.%d.%d", in.ID, i), names[arg]} {
							idx := 2*i + j
							slot := fmt.Sprintf("%%sir.pack.%d.%d", in.ID, idx)
							out.Emit(canonicalGEP, slot, "inbounds ", targetArray(2*len(in.Args), "ptr"), pack, "i32", "0", "i32", strconv.Itoa(idx))
							out.Emit(canonicalStore, "ptr", value, slot)
						}
					}
				}
				out.Call(string(n), "ptr", "tj_struct_fixed", TargetArg{"ptr", fmt.Sprintf("%%sir.type.%d", in.ID)}, TargetArg{"i32", fmt.Sprint(len(in.Args))}, TargetArg{"ptr", string(pack)})
				continue
			case FieldRead:
				if ManagedType(in.Type()) {
					out.Call(string(n), "ptr", "tj_field", TargetArg{"ptr", string(names[in.Args[0]])}, TargetArg{"ptr", fmt.Sprintf("%%sir.field.%d", in.ID)})
				} else {
					out.Call(string(n), string(in.Type()), fmt.Sprintf("tj_field_%s", Accessor(in.Type())), TargetArg{"ptr", string(names[in.Args[0]])}, TargetArg{"ptr", fmt.Sprintf("%%sir.field.%d", in.ID)})
					out.Call("", "void", "tj_gc_poll")
				}
				continue
			case ScalarFieldWrite:
				out.Call("", "void", "tj_field_set_"+Accessor(types[in.Args[1]])+"_raw", TargetArg{"ptr", names[in.Args[0]]}, TargetArg{"ptr", fmt.Sprintf("%%sir.field.%d", in.ID)}, TargetArg{string(types[in.Args[1]]), names[in.Args[1]]})
				out.Call("", "void", "tj_gc_poll")
				continue
			case FieldWrite:
				if redundantField || privateEdges[in.ID] {
					out.Emit(canonicalComment, "; TJ static identical private edge")
					out.Call("", "void", "tj_gc_poll")
					continue
				}
				if src, ok := direct[in.Args[1]]; ok {
					out.Call("", "void", "tj_field_set_"+Accessor(types[src])+"_raw", TargetArg{"ptr", names[in.Args[0]]}, TargetArg{"ptr", fmt.Sprintf("%%sir.field.%d", in.ID)}, TargetArg{string(types[src]), names[src]})
					out.Call("", "void", "tj_gc_poll")
					continue
				}
				out.Call("", "ptr", "tj_setfield", TargetArg{"ptr", string(names[in.Args[0]])}, TargetArg{"ptr", fmt.Sprintf("%%sir.field.%d", in.ID)}, TargetArg{"ptr", string(names[in.Args[1]])})
				out.Call("", "void", "tj_gc_poll")
				continue
			case MapWrite, ArrayWrite:
				if in.Op == ArrayWrite && privateEdges[in.ID] {
					out.Emit(canonicalComment, "; TJ static identical private array edge")
					out.Call("", "void", "tj_gc_poll")
					continue
				}
				if in.Literal == "raw" {
					elem := ArrayElem(types[in.Args[0]])
					accessor := Accessor(elem)
					if ManagedType(elem) {
						accessor = "ref"
					}
					out.Call("", "void", "tj_array_set_"+accessor+"_raw", TargetArg{"ptr", names[in.Args[0]]}, TargetArg{"i64", names[in.Args[1]]}, TargetArg{string(LLVMType(elem)), names[in.Args[2]]})
					out.Call("", "void", "tj_gc_poll")
					continue
				}
				out.Call("", "ptr", "tj_setindex", TargetArg{"ptr", string(names[in.Args[0]])}, TargetArg{"ptr", string(names[in.Args[1]])}, TargetArg{"ptr", string(names[in.Args[2]])})
				out.Call("", "void", "tj_gc_poll")
				continue
			case ArrayNew, MapNew:
				pack := "null"
				packType := "ptr"
				if in.Literal == "raw" {
					packType = string(ArrayElem(in.Type()))
				}
				if len(in.Args) > 0 {
					pack = fmt.Sprintf("%%sir.pack.%d", in.ID)
					for i, arg := range in.Args {
						out.Emit(canonicalGEP, targetPack(in.ID)+"."+strconv.Itoa(i), "inbounds ", targetArray(len(in.Args), Type(packType)), pack, "i32", "0", "i32", strconv.Itoa(i))
						out.Emit(canonicalStore, packType, names[arg], targetPack(in.ID)+"."+strconv.Itoa(i))
					}
				}
				runtime, count := "tj_array_fixed", len(in.Args)
				if in.Literal == "raw" {
					runtime = "tj_array_" + Accessor(ArrayElem(in.Type())) + "_fixed"
				}
				if in.Op == MapNew {
					runtime = "tj_map_fixed_fresh"
					count /= 2
				}
				out.Call(string(n), "ptr", string(runtime), TargetArg{"i32", fmt.Sprint(count)}, TargetArg{"ptr", string(pack)})
				continue
			case ArrayRead, MapRead:
				if in.Literal == "raw" {
					accessor := Accessor(in.Type())
					if ManagedType(in.Type()) {
						accessor = "ref"
					}
					out.Call(string(n), string(LLVMType(in.Type())), "tj_array_index_"+accessor+"_raw", TargetArg{"ptr", names[in.Args[0]]}, TargetArg{"i64", names[in.Args[1]]})
				} else if ManagedType(in.Type()) {
					out.Call(string(n), "ptr", "tj_index", TargetArg{"ptr", string(names[in.Args[0]])}, TargetArg{"ptr", string(names[in.Args[1]])})
				} else {
					out.Call(string(n), string(in.Type()), fmt.Sprintf("tj_index_%s", Accessor(in.Type())), TargetArg{"ptr", string(names[in.Args[0]])}, TargetArg{"ptr", string(names[in.Args[1]])})
				}
				if executable && !ManagedType(in.Type()) {
					out.Call("", "void", "tj_gc_poll")
				}
				continue
			case Call:
				sig := f.Signatures[in.Literal]
				args := make([]TargetArg, len(in.Args))
				for i, arg := range in.Args {
					args[i] = TargetArg{string(LLVMType(sig.Param(i))), names[arg]}
				}
				out.Call(string(n), string(LLVMType(in.Type())), DirectCallSymbol(in.Literal), args...)
				if executable && !ManagedType(in.Type()) {
					out.Call("", "void", "tj_gc_poll")
				}
				continue
			}
			typ := types[in.Args[0]]
			if in.Op == IntegerCast {
				out.integerCast(n, typ, in.Type(), names[in.Args[0]])
				continue
			}
			if in.Op == FixedBinary {
				out.fixedBinary(n, typ, in.Literal, names[in.Args[0]], names[in.Args[1]])
				continue
			}
			if in.Op == FixedText {
				src := names[in.Args[0]]
				if FixedWidth(typ) < 64 {
					out.integerCast(n+".wide", typ, UInt64, src)
					src = n + ".wide"
				}
				symbol := "tj_uint_to_string"
				if SignedFixed(typ) {
					symbol = "tj_sint_to_string"
				}
				out.Call(n, "ptr", symbol, TargetArg{"i64", src})
				continue
			}
			if in.Op == IntToFloat {
				out.Emit(canonicalCast, n, "sitofp", "i64", names[in.Args[0]], "double")
				continue
			}
			if in.Op == Neg {
				if typ == Float {
					out.Emit(canonicalUnary, n, "fneg", "double", names[in.Args[0]])
				} else {
					out.Emit(canonicalBinary, n, "sub", "i64", "0", names[in.Args[0]])
				}
				continue
			}
			if in.Op == Not {
				out.Emit(canonicalBinary, n, "xor", "i1", names[in.Args[0]], "true")
				continue
			}
			op := in.Op.String()
			if in.Op == Shl || in.Op == AShr {
				rhs := names[in.Args[1]]
				if count, err := strconv.ParseInt(rhs, 10, 64); err != nil || count < 0 || count >= 64 {
					masked := n + ".shift.count"
					out.Emit(canonicalBinary, masked, "and", "i64", rhs, "63")
					rhs = masked
				}
				out.Emit(canonicalBinary, n, op, "i64", names[in.Args[0]], rhs)
				continue
			}
			if typ == Int && (in.Op == Div || in.Op == Rem) {
				if divisor, err := strconv.ParseInt(names[in.Args[1]], 10, 64); err == nil && divisor != 0 && divisor != -1 {
					out.Emit(canonicalBinary, n, "s"+op, "i64", names[in.Args[0]], names[in.Args[1]])
				} else {
					out.Call(string(n), "i64", fmt.Sprintf("tj_int_%s", op), TargetArg{"i64", string(names[in.Args[0]])}, TargetArg{"i64", string(names[in.Args[1]])})
				}
				continue
			}
			if IsCompare(in.Op) {
				if typ == Float {
					op = "fcmp " + map[Op]string{Eq: "oeq", Ne: "une", Lt: "olt", Le: "ole", Gt: "ogt", Ge: "oge"}[in.Op]
				} else {
					op = "icmp " + op
				}
			} else if typ == Float {
				op = "f" + op
			}
			out.Emit(canonicalBinary, n, op, string(typ), names[in.Args[0]], names[in.Args[1]])
		}
		e := b.End
		if e.Kind == "ret" || e.Kind == "raise" {
			if executable {
				if leaf {
					out.Emit(canonicalComment, "; TJ scalar region leave")
				} else {
					out.Call("", "void", "tj_gc_leave", TargetArg{"ptr", "%sir.gc.frame"})
				}
			}
			value := names[e.Value]
			if e.Kind == "raise" {
				value = "0"
				if ManagedType(f.Result()) {
					value = "null"
				} else if f.Result() == Float {
					value = "0.0"
				}
			}
			out.Emit(canonicalRet, string(LLVMType(f.Result())), value)
		} else if e.Kind == "br" {
			out.Emit(canonicalBranch, blockLabel(e.Targets[0]))
		} else {
			out.Emit(canonicalCond, names[e.Value], "sir.b"+strconv.Itoa(e.Targets[0]), "sir.b"+strconv.Itoa(e.Targets[1]))
		}
	}
	return out, nil
}

func blockLabel(b int) string {
	if b == 0 {
		return "entry"
	}
	return fmt.Sprintf("sir.b%d", b)
}

// CanUpcast consults checked nominal subtype edges, never arbitrary pointer types.
func CanUpcast(objects map[Type]ObjectSchema, from, to Type) bool {
	if ObjectName(from) == "" || ObjectName(to) == "" {
		return false
	}
	if _, ok := objects[to]; !ok {
		return false
	}
	for _, t := range objects[from].Upcasts {
		if t == to {
			return true
		}
	}
	return false
}

// Static call aliases are registered only from checked class declarations.
func DirectCallSymbol(name string) string {
	const prefix = "__tj_local_static_call_"
	if strings.HasPrefix(name, prefix) {
		return "tj_method_" + strings.TrimPrefix(name, prefix)
	}
	return "tj_fn_" + name
}

// These operations have two integer operands and an integer result.
// Raw shifts mask the count at serialization; source lowering checks range.
func IsBitwise(op Op) bool {
	return op == BitAnd || op == BitOr || op == BitXor || op == Shl || op == AShr
}
