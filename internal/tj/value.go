package tj

import (
	"fmt"
	"math"
	"sort"
	"strconv"
	"strings"
)

type ValueTag uint8

const (
	ValueNull ValueTag = iota
	ValueBool
	ValueInt
	ValueFloat
	ValueString
	ValueObject
	ValueBytes
	ValueTask
	ValueUInt8
	ValueUInt16
	ValueUInt32
	ValueUInt64
	ValueSInt8
	ValueSInt16
	ValueSInt32
)

type TJValue struct {
	Tag ValueTag
	B   bool
	I   int64
	F   float64
	S   uint32
	O   uint64
}

func NullValue() TJValue           { return TJValue{Tag: ValueNull} }
func BoolValue(v bool) TJValue     { return TJValue{Tag: ValueBool, B: v} }
func IntValue(v int64) TJValue     { return TJValue{Tag: ValueInt, I: v} }
func FloatValue(v float64) TJValue { return TJValue{Tag: ValueFloat, F: v} }
func (v TJValue) String() string {
	switch v.Tag {
	case ValueNull:
		return "null"
	case ValueBool:
		if v.B {
			return "true"
		}
		return "false"
	case ValueTask:
		return "<task>"
	case ValueUInt8, ValueUInt16, ValueUInt32, ValueUInt64, ValueSInt8, ValueSInt16, ValueSInt32:
		return fixedVMString(v)
	case ValueInt:
		return fmt.Sprint(v.I)
	case ValueFloat:
		return fmt.Sprint(v.F)
	case ValueString:
		return fmt.Sprintf("<string:%d>", v.S)
	case ValueObject:
		return fmt.Sprintf("<object:%d>", v.O)
	}
	return "<invalid>"
}

type TJObjectKind uint8

const (
	ObjectArray TJObjectKind = iota + 1
	ObjectMap
	ObjectStruct
	ObjectFrame
	ObjectCell
	ObjectBytearray
	ObjectError
)

type TJMapEntry struct{ Key, Value TJValue }
type ArenaObject struct {
	ID                 uint64
	Kind               TJObjectKind
	Marked             bool
	CompilerSealed     bool
	CompilerDeepSealed bool
	Binary             []byte
	Array              []TJValue
	Entries            []TJMapEntry
	Fields             map[string]TJValue
	TypeName           string
	Parent             TJValue
	Mutable            bool
	DeclaredType       string
}
type TJMemory struct {
	objects                             map[uint64]*ArenaObject
	next                                uint64
	strings                             []string
	stringIDs                           map[string]uint32
	allocations, collections, reclaimed uint64
	threshold                           int
}

func NewTJMemory() *TJMemory {
	return &TJMemory{objects: map[uint64]*ArenaObject{}, next: 1, strings: []string{""}, stringIDs: map[string]uint32{"": 0}, threshold: 128}
}
func (m *TJMemory) Intern(s string) uint32 {
	if id, ok := m.stringIDs[s]; ok {
		return id
	}
	id := uint32(len(m.strings))
	m.strings = append(m.strings, s)
	m.stringIDs[s] = id
	return id
}
func (m *TJMemory) String(id uint32) (string, bool) {
	if int(id) >= len(m.strings) {
		return "", false
	}
	return m.strings[id], true
}
func (m *TJMemory) BytesValue(s string) TJValue  { return TJValue{Tag: ValueBytes, S: m.Intern(s)} }
func (m *TJMemory) StringValue(s string) TJValue { return TJValue{Tag: ValueString, S: m.Intern(s)} }
func (m *TJMemory) alloc(o *ArenaObject) TJValue {
	o.ID = m.next
	m.next++
	m.objects[o.ID] = o
	m.allocations++
	return TJValue{Tag: ValueObject, O: o.ID}
}
func (m *TJMemory) NewBytearray(n int) TJValue {
	return m.alloc(&ArenaObject{Kind: ObjectBytearray, Binary: make([]byte, n)})
}
func (m *TJMemory) BinaryData(x TJValue) ([]byte, bool) {
	if x.Tag == ValueBytes {
		s, ok := m.String(x.S)
		return []byte(s), ok
	}
	if o, ok := m.Object(x); ok && o.Kind == ObjectBytearray {
		return o.Binary, true
	}
	return nil, false
}
func (m *TJMemory) NewArray(a []TJValue) TJValue {
	return m.alloc(&ArenaObject{Kind: ObjectArray, Array: append([]TJValue(nil), a...)})
}
func (m *TJMemory) NewMap(e []TJMapEntry) TJValue {
	return m.alloc(&ArenaObject{Kind: ObjectMap, Entries: append([]TJMapEntry(nil), e...)})
}
func (m *TJMemory) NewStruct(n string, f map[string]TJValue) TJValue {
	c := map[string]TJValue{}
	for k, v := range f {
		c[k] = v
	}
	return m.alloc(&ArenaObject{Kind: ObjectStruct, TypeName: n, Fields: c})
}
func (m *TJMemory) NewFrame(parent TJValue) TJValue {
	return m.alloc(&ArenaObject{Kind: ObjectFrame, Parent: parent, Fields: map[string]TJValue{}})
}
func (m *TJMemory) NewCell(v TJValue, mutable bool, typ string) TJValue {
	return m.alloc(&ArenaObject{Kind: ObjectCell, Array: []TJValue{v}, Mutable: mutable, DeclaredType: typ})
}
func (m *TJMemory) Object(v TJValue) (*ArenaObject, bool) {
	if v.Tag != ValueObject {
		return nil, false
	}
	o, ok := m.objects[v.O]
	return o, ok
}
func (m *TJMemory) SetField(v TJValue, n string, x TJValue) error {
	o, ok := m.Object(v)
	if !ok || (o.Kind != ObjectStruct && o.Kind != ObjectFrame) {
		return fmt.Errorf("field assignment requires a TJ object")
	}
	if o.CompilerSealed {
		return fmt.Errorf("compiler-sealed object is read-only")
	}
	if o.Kind == ObjectStruct {
		if _, ok = o.Fields[n]; !ok {
			return fmt.Errorf("unknown field %q", n)
		}
	}
	o.Fields[n] = x
	return nil
}
func (m *TJMemory) SetIndex(v, k, x TJValue) error {
	o, ok := m.Object(v)
	if !ok {
		return fmt.Errorf("index assignment requires a TJ collection")
	}
	if o.CompilerSealed {
		return fmt.Errorf("compiler-sealed object is read-only")
	}
	switch o.Kind {
	case ObjectArray:
		if k.Tag != ValueInt || k.I < 0 || k.I >= int64(len(o.Array)) {
			return fmt.Errorf("array index out of range")
		}
		o.Array[k.I] = x
		return nil
	case ObjectMap:
		for i := range o.Entries {
			if EqualValue(o.Entries[i].Key, k) {
				o.Entries[i].Value = x
				return nil
			}
		}
		o.Entries = append(o.Entries, TJMapEntry{k, x})
		return nil
	}
	return fmt.Errorf("value is not index-assignable")
}
func (m *TJMemory) GetIndex(v, k TJValue) (TJValue, bool) {
	o, ok := m.Object(v)
	if !ok {
		return NullValue(), false
	}
	switch o.Kind {
	case ObjectArray:
		if k.Tag == ValueInt && k.I >= 0 && k.I < int64(len(o.Array)) {
			return o.Array[k.I], true
		}
	case ObjectBytearray:
		if k.Tag == ValueInt && k.I >= 0 && k.I < int64(len(o.Binary)) {
			return IntValue(int64(o.Binary[k.I])), true
		}
	case ObjectMap:
		for _, e := range o.Entries {
			if EqualValue(e.Key, k) {
				return e.Value, true
			}
		}
	}
	return NullValue(), false
}
func EqualValue(a, b TJValue) bool {
	if a.Tag != b.Tag {
		return false
	}
	switch a.Tag {
	case ValueNull:
		return true
	case ValueBool:
		return a.B == b.B
	case ValueInt, ValueTask, ValueUInt8, ValueUInt16, ValueUInt32, ValueUInt64, ValueSInt8, ValueSInt16, ValueSInt32:
		return a.I == b.I
	case ValueFloat:
		return a.F == b.F || math.IsNaN(a.F) && math.IsNaN(b.F)
	case ValueString, ValueBytes:
		return a.S == b.S
	case ValueObject:
		return a.O == b.O
	}
	return false
}
func (m *TJMemory) Collect(roots []TJValue) {
	live := map[uint64]bool{}
	var visit func(TJValue)
	visit = func(v TJValue) {
		if v.Tag != ValueObject || live[v.O] {
			return
		}
		o, ok := m.objects[v.O]
		if !ok {
			return
		}
		live[v.O] = true
		visit(o.Parent)
		for _, x := range o.Array {
			visit(x)
		}
		for _, e := range o.Entries {
			visit(e.Key)
			visit(e.Value)
		}
		for _, x := range o.Fields {
			visit(x)
		}
	}
	for _, r := range roots {
		visit(r)
	}
	for id, o := range m.objects {
		if live[id] {
			o.Marked = true
		} else {
			delete(m.objects, id)
			m.reclaimed++
		}
	}
	m.collections++
	m.threshold = len(m.objects)*2 + 128
}
func (m *TJMemory) MaybeCollect(r []TJValue) {
	if len(m.objects) >= m.threshold {
		m.Collect(r)
	}
}
func (m *TJMemory) Stats() (int, uint64, uint64, uint64, int) {
	return len(m.objects), m.allocations, m.collections, m.reclaimed, len(m.strings)
}
func (m *TJMemory) Format(v TJValue) string {
	switch v.Tag {
	case ValueNull:
		return "null"
	case ValueBool:
		if v.B {
			return "true"
		}
		return "false"
	case ValueTask:
		return "<task>"
	case ValueUInt8, ValueUInt16, ValueUInt32, ValueUInt64, ValueSInt8, ValueSInt16, ValueSInt32:
		return fixedVMString(v)
	case ValueInt:
		return fmt.Sprint(v.I)
	case ValueFloat:
		return fmt.Sprint(v.F)
	case ValueBytes:
		s, _ := m.String(v.S)
		return fmt.Sprintf("bytes(%x)", s)
	case ValueString:
		s, _ := m.String(v.S)
		return s
	case ValueObject:
		o, ok := m.Object(v)
		if !ok {
			return "<collected>"
		}
		switch o.Kind {
		case ObjectArray:
			a := make([]string, len(o.Array))
			for i, x := range o.Array {
				a[i] = m.Format(x)
			}
			return "[" + strings.Join(a, ", ") + "]"
		case ObjectMap:
			return fmt.Sprintf("<map:%d>", len(o.Entries))
		case ObjectStruct:
			return "<" + o.TypeName + ">"
		case ObjectBytearray:
			return fmt.Sprintf("bytearray(%d)", len(o.Binary))
		case ObjectError:
			return m.Format(o.Array[1])
		case ObjectFrame:
			return "<frame>"
		case ObjectCell:
			if len(o.Array) > 0 {
				return m.Format(o.Array[0])
			}
		}
	}
	return "<invalid>"
}

// SealGraph is a compiler-internal operation. Every alias observes the same
// read-only aggregate; scalar and binary values are not modified.
func (m *TJMemory) SealGraph(v TJValue) {
	todo := []TJValue{v}
	for len(todo) > 0 {
		x := todo[len(todo)-1]
		todo = todo[:len(todo)-1]
		o, ok := m.Object(x)
		if !ok || o.CompilerDeepSealed {
			continue
		}
		switch o.Kind {
		case ObjectArray:
			o.CompilerSealed = true
			o.CompilerDeepSealed = true
			todo = append(todo, o.Array...)
		case ObjectMap:
			o.CompilerSealed = true
			o.CompilerDeepSealed = true
			for _, e := range o.Entries {
				todo = append(todo, e.Key, e.Value)
			}
		case ObjectStruct:
			o.CompilerSealed = true
			o.CompilerDeepSealed = true
			for _, v := range o.Fields {
				todo = append(todo, v)
			}
		}
	}
}

// StringConversion mirrors the native formatter for interpolation/toString.
// Keep Format's diagnostic representation unchanged. Bound recursive graphs.
func (m *TJMemory) StringConversion(v TJValue) string {
	var b strings.Builder
	var write func(TJValue, bool, int)
	write = func(v TJValue, nested bool, depth int) {
		if depth > 32 {
			b.WriteString("<depth-limit>")
			return
		}
		switch v.Tag {
		case ValueFloat:
			b.WriteString(strconv.FormatFloat(v.F, 'g', 15, 64))
		case ValueString:
			s, _ := m.String(v.S)
			if !nested {
				b.WriteString(s)
				return
			}
			b.WriteByte('"')
			for i := 0; i < len(s); i++ {
				c := s[i]
				switch c {
				case '\\':
					b.WriteString(`\\`)
				case '"':
					b.WriteString(`\"`)
				case '\n':
					b.WriteString(`\n`)
				case '\r':
					b.WriteString(`\r`)
				case '\t':
					b.WriteString(`\t`)
				default:
					if c < 32 {
						fmt.Fprintf(&b, `\u%04x`, c)
					} else {
						b.WriteByte(c)
					}
				}
			}
			b.WriteByte('"')
		case ValueObject:
			o, ok := m.Object(v)
			if !ok {
				b.WriteString("<collected>")
				return
			}
			switch o.Kind {
			case ObjectArray:
				b.WriteByte('[')
				for i, x := range o.Array {
					if i > 0 {
						b.WriteString(", ")
					}
					write(x, true, depth+1)
				}
				b.WriteByte(']')
			case ObjectMap:
				b.WriteByte('{')
				for i, x := range o.Entries {
					if i > 0 {
						b.WriteString(", ")
					}
					write(x.Key, true, depth+1)
					b.WriteString(": ")
					write(x.Value, true, depth+1)
				}
				b.WriteByte('}')
			case ObjectStruct:
				b.WriteString(o.TypeName)
				b.WriteByte('{')
				names := make([]string, 0, len(o.Fields))
				for k := range o.Fields {
					names = append(names, k)
				}
				sort.Strings(names)
				for i, k := range names {
					if i > 0 {
						b.WriteString(", ")
					}
					b.WriteString(k)
					b.WriteString(": ")
					write(o.Fields[k], true, depth+1)
				}
				b.WriteByte('}')
			default:
				b.WriteString(m.Format(v))
			}
		default:
			b.WriteString(m.Format(v))
		}
	}
	write(v, false, 0)
	return b.String()
}
