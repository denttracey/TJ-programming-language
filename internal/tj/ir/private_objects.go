package ir

import (
	"strconv"

	"tjlang/internal/tj/knob"
)

// PrivateAccessors admits verified linear accessors. The default path retains
// its closed-world effect gate. Opt-in aggregate-call expansion instead checks
// every operation transactionally in the private interpreter: virtual identities
// may only cross an expanded call and never escape the scalar-returning caller.
func PrivateAccessors(fs []*Function) map[string]*Function {
	out := map[string]*Function{}
	var candidates []*Function
	boundary := knob.CompilerPrivateAggregateCalls.Get() == "1" || knob.CompilerNativeAggregateABI.Get() == "1"
	for _, f := range fs {
		if len(f.Blocks) != 1 || len(f.Blocks[0].Instructions) > 32 {
			continue
		}
		factory := boundary && f.Objects[f.Result()].Constructible
		if !ScalarType(f.Result()) && !factory {
			continue
		}
		hasManaged, ok := false, true
		for _, t := range f.Params() {
			if ManagedType(t) {
				hasManaged = true
			} else if !ScalarType(t) {
				ok = false
			}
		}
		for _, in := range f.Blocks[0].Instructions {
			switch in.Op {
			case Root, Box, Const, Add, Sub, Mul, Neg, Not, Eq, Ne, Lt, Le, Gt, Ge, FieldRead, FieldWrite, ScalarFieldWrite, ArrayRead, ArrayWrite, MapRead, MapWrite, Poll:
			case ObjectNew, ScalarObjectNew, Call:
				ok = ok && boundary
			default:
				ok = false
			}
		}
		if (hasManaged || factory) && ok {
			if boundary {
				// All operations are re-interpreted transactionally; no virtual
				// reference can enter an opaque call or the final return.
				if err := f.VerifyFast(); err == nil {
					out[f.Name] = f
				}
				continue
			}
			candidates = append(candidates, f)
		}
	}
	if boundary {
		return out
	}
	m, err := AnalyzeEffects(candidates)
	if err != nil {
		return out
	}
	for i, e := range m.Functions {
		ok := !e.Opaque
		for _, p := range e.Params {
			if p.Retain || p.ReturnPath != "" {
				ok = false
			}
		}
		if ok {
			out[e.Name] = candidates[i]
		}
	}
	return out
}

type virtualRef struct {
	kind byte
	id   ValueID
}

const (
	virtualScalar    byte = 1
	virtualBox       byte = 2
	virtualAggregate byte = 3
	virtualNull      byte = 4
	virtualManaged   byte = 5 // real, independently rooted reference
)

type virtualObject struct {
	typ    Type
	values []virtualRef
	stack  ValueID
	keys   []int64
}
type virtualState struct {
	out         *Function
	objects     []virtualObject
	constants   map[ValueID]int64
	accessors   map[string]*Function
	budget      int
	allocations int
	boundary    bool
}

func (s *virtualState) poll() { s.out.Emit(0, Void, Poll, "") }
func (s *virtualState) field(obj virtualRef, name string) int {
	if obj.kind != virtualAggregate {
		return -1
	}
	for i, f := range s.out.Objects[s.objects[obj.id].typ].Fields {
		if f.Name == name {
			return i
		}
	}
	return -1
}
func (s *virtualState) index(obj, idx virtualRef) int {
	if obj.kind != virtualAggregate || idx.kind != virtualBox || ArrayElem(s.objects[obj.id].typ) == "" {
		return -1
	}
	n, ok := s.constants[idx.id]
	if !ok || n < 0 || n >= int64(len(s.objects[obj.id].values)) {
		return -1
	}
	return int(n)
}

func (s *virtualState) mapKey(ref virtualRef) (int64, bool) {
	if ref.kind != virtualBox {
		return 0, false
	}
	n, ok := s.constants[ref.id]
	return n, ok
}
func (obj *virtualObject) mapIndex(key int64) int {
	for i, k := range obj.keys {
		if k == key {
			return i
		}
	}
	return -1
}
func (obj *virtualObject) mapPut(key int64, v virtualRef) {
	i := obj.mapIndex(key)
	if i < 0 {
		obj.keys = append(obj.keys, key)
		obj.values = append(obj.values, v)
	} else {
		obj.values[i] = v
	}
}

// Materialize only scalar payloads, never managed headers or pointers. The
// same virtual identity is used by all aliases before and after placement.
func (s *virtualState) stackArray(obj *virtualObject) bool {
	if obj.stack >= 0 {
		return true
	}
	typ := StackArrayType(ArrayElem(obj.typ), len(obj.values))
	if typ == "" {
		return false
	}
	args := []ValueID{}
	for _, v := range obj.values {
		if v.kind != virtualBox {
			return false
		}
		args = append(args, v.id)
	}
	obj.stack = s.out.Emit(0, typ, StackArrayNew, "", args...)
	return true
}

// The private representation never enters generated code as a managed pointer.
// All references must be resolved in this interpreter or the rewrite fails.
// Root/field/index polls are kept; inlined accessors retain entry/call polls.
func (s *virtualState) execute(f *Function, params []virtualRef, depth int) (virtualRef, bool) {
	bad := virtualRef{}
	if depth > 3 || (!s.boundary && depth > 1) || len(params) != f.ParamCount() || f.Next < ValueID(len(params)) || f.Next > 4096 || len(f.Blocks) != 1 || f.Blocks[0].End.Kind != "ret" {
		return bad, false
	}
	// A bounded verified value-ID space needs no hash table.
	refs := make([]virtualRef, f.Next)
	for i, v := range params {
		refs[ValueID(i)] = v
	}
	var scratch []virtualRef
	for _, in := range f.Blocks[0].Instructions {
		s.budget--
		if s.budget < 0 {
			return bad, false
		}
		if cap(scratch) < len(in.Args) {
			scratch = make([]virtualRef, len(in.Args))
		}
		args := scratch[:len(in.Args)]
		for i, a := range in.Args {
			args[i] = refs[a]
			if args[i].kind == 0 {
				return bad, false
			}
		}
		var r virtualRef
		switch in.Op {
		case Root:
			if args[0].kind == virtualManaged {
				break
			}
			if args[0].kind != virtualBox && args[0].kind != virtualAggregate && args[0].kind != virtualNull {
				return bad, false
			}
			if in.Args[0] >= ValueID(f.ParamCount()) {
				s.poll()
			}
		case Box:
			if args[0].kind != virtualScalar {
				return bad, false
			}
			r = virtualRef{virtualBox, args[0].id}
		case Null:
			r = virtualRef{virtualNull, 0}
		case StringNew, Widen, RuntimeCall, RawPacked, Unbox:
			if knob.CompilerNativeAggregateRefs.Get() != "1" || ((in.Op == RuntimeCall || in.Op == RawPacked) && in.Literal != "len") {
				return bad, false
			}
			ids := []ValueID{}
			for _, a := range args {
				if a.kind != virtualManaged {
					return bad, false
				}
				ids = append(ids, a.id)
			}
			id := s.out.Emit(0, in.Type(), in.Op, in.Literal, ids...)
			if ManagedType(in.Type()) {
				s.out.Emit(0, Void, Root, "", id)
				r = virtualRef{virtualManaged, id}
			} else if ScalarType(in.Type()) {
				r = virtualRef{virtualScalar, id}
			} else {
				return bad, false
			}
		case ArrayNew, ObjectNew, ScalarObjectNew, ClassNew:
			for i, a := range args {
				if in.Op == ScalarObjectNew && a.kind == virtualScalar {
					args[i].kind = virtualBox
					continue
				}
				if a.kind != virtualBox && a.kind != virtualAggregate && !(a.kind == virtualManaged && (in.Op == ObjectNew || in.Op == ScalarObjectNew)) && !(in.Op == ClassNew && a.kind == virtualNull) {
					return bad, false
				}
			}
			r = virtualRef{virtualAggregate, ValueID(len(s.objects))}
			s.objects = append(s.objects, virtualObject{typ: in.Type(), values: append([]virtualRef(nil), args...), stack: -1})
			s.allocations++
		case MapNew:
			if MapKey(in.Type()) != Int {
				return bad, false
			}
			obj := virtualObject{typ: in.Type(), stack: -1}
			for i := 0; i < len(args); i += 2 {
				k, ok := s.mapKey(args[i])
				v := args[i+1]
				if !ok || (v.kind != virtualBox && v.kind != virtualAggregate) {
					return bad, false
				}
				obj.mapPut(k, v)
			}
			r = virtualRef{virtualAggregate, ValueID(len(s.objects))}
			s.objects = append(s.objects, obj)
			s.allocations++
		case MapRead, MapWrite:
			if args[0].kind != virtualAggregate {
				return bad, false
			}
			obj := &s.objects[args[0].id]
			if MapKey(obj.typ) != Int {
				return bad, false
			}
			k, ok := s.mapKey(args[1])
			if !ok {
				return bad, false
			}
			if in.Op == MapWrite {
				v := args[2]
				if v.kind != virtualBox && v.kind != virtualAggregate {
					return bad, false
				}
				obj.mapPut(k, v)
				s.poll()
				break
			}
			i := obj.mapIndex(k)
			if i < 0 {
				return bad, false
			}
			r = obj.values[i]
			if ScalarType(in.Type()) {
				if r.kind != virtualBox {
					return bad, false
				}
				r.kind = virtualScalar
				s.poll()
			} else if r.kind != virtualAggregate {
				return bad, false
			}

		case FieldRead, FieldWrite, ScalarFieldWrite, ArrayRead, ArrayWrite:
			if args[0].kind == virtualManaged {
				if knob.CompilerNativeAggregateRefs.Get() != "1" || (in.Op != FieldRead && in.Op != ArrayRead) {
					return bad, false
				}
				ids := []ValueID{args[0].id}
				if in.Op == ArrayRead {
					a := args[1]
					if in.Literal == "raw" {
						if a.kind != virtualScalar {
							return bad, false
						}
						ids = append(ids, a.id)
					} else {
						if a.kind != virtualBox {
							return bad, false
						}
						v := s.out.Emit(0, BoxType(Int), Box, "", a.id)
						s.out.Emit(0, Void, Root, "", v)
						ids = append(ids, v)
					}
				}
				v := s.out.Emit(0, in.Type(), in.Op, in.Literal, ids...)
				if ManagedType(in.Type()) {
					s.out.Emit(0, Void, Root, "", v)
					r = virtualRef{virtualManaged, v}
				} else if ScalarType(in.Type()) {
					r = virtualRef{virtualScalar, v}
				} else {
					return bad, false
				}
				break
			}
			idx := -1
			if in.Op == FieldRead || in.Op == FieldWrite || in.Op == ScalarFieldWrite {
				idx = s.field(args[0], in.Literal)
			} else {
				idx = s.index(args[0], args[1])
			}
			if args[0].kind != virtualAggregate {
				return bad, false
			}
			obj := &s.objects[args[0].id]
			if (in.Op == ArrayRead || in.Op == ArrayWrite) && (idx < 0 || obj.stack >= 0) {
				if args[1].kind != virtualBox || !s.stackArray(obj) {
					return bad, false
				}
				if in.Op == ArrayRead {
					r = virtualRef{virtualScalar, s.out.Emit(0, in.Type(), StackArrayRead, "", obj.stack, args[1].id)}
				} else {
					if args[2].kind != virtualBox {
						return bad, false
					}
					s.out.Emit(0, Void, StackArrayWrite, "", obj.stack, args[1].id, args[2].id)
				}
				s.poll()
				break
			}
			if idx < 0 {
				return bad, false
			}

			if in.Op == FieldWrite || in.Op == ScalarFieldWrite || in.Op == ArrayWrite {
				v := args[len(args)-1]
				if in.Op == ScalarFieldWrite && v.kind == virtualScalar {
					v.kind = virtualBox
				}
				if v.kind != virtualBox && v.kind != virtualAggregate && !(v.kind == virtualManaged && knob.CompilerNativeAggregateRefs.Get() == "1" && in.Op == FieldWrite && ManagedType(f.FieldType(obj.typ, in.Literal))) {
					return bad, false
				}
				obj.values[idx] = v
				s.poll()
			} else {
				r = obj.values[idx]
				if ScalarType(in.Type()) {
					if r.kind != virtualBox {
						return bad, false
					}
					r.kind = virtualScalar
					s.poll()
				} else if r.kind == virtualManaged {
					s.poll()
				} else if r.kind != virtualAggregate {
					return bad, false
				}
			}
		case ClassInit, MethodCall:
			if args[0].kind != virtualAggregate || depth != 0 {
				return bad, false
			}
			typ := s.objects[args[0].id].typ
			name := in.Literal
			if in.Op == ClassInit {
				name = "init"
			}
			target := s.accessors[string(typ)+"#"+name]
			if target == nil || target.ParamCount() != len(args) {
				return bad, false
			}
			for i, t := range target.Params() {
				if (ManagedType(t) && args[i].kind != virtualAggregate) || (ScalarType(t) && args[i].kind != virtualScalar) {
					return bad, false
				}
			}
			s.poll()
			v, ok := s.execute(target, args, depth+1)
			if !ok {
				return bad, false
			}
			if in.Op == MethodCall {
				r = v
			}
			s.poll()

		case Call:
			if clone := s.accessors["@abi:"+in.Literal]; clone != nil && !nativeAliasConflict(clone, args) {
				var ok bool
				r, ok = s.nativeAggregateCall(s.accessors[in.Literal], clone, args)
				if !ok {
					return bad, false
				}
			} else if target := s.accessors[in.Literal]; target != nil && (depth == 0 || s.boundary) {
				// Argument evaluation is already complete. No virtual pointer crosses ABI.
				for i, t := range target.Params() {
					if (ManagedType(t) && args[i].kind != virtualAggregate) || (ScalarType(t) && args[i].kind != virtualScalar) {
						return bad, false
					}
				}
				s.poll()
				var ok bool
				r, ok = s.execute(target, args, depth+1)
				if !ok {
					return bad, false
				}
				s.poll()
			} else {
				ids := []ValueID{}
				for _, a := range args {
					if a.kind != virtualScalar {
						return bad, false
					}
					ids = append(ids, a.id)
				}
				if !ScalarType(in.Type()) {
					return bad, false
				}
				r = virtualRef{virtualScalar, s.out.Emit(0, in.Type(), in.Op, in.Literal, ids...)}
				s.poll()
			}
		case Const, Add, Sub, Mul, Div, Rem, Neg, Not, Eq, Ne, Lt, Le, Gt, Ge, Poll, Alloca, Load, Store:
			ids := []ValueID{}
			for _, a := range args {
				if a.kind != virtualScalar {
					return bad, false
				}
				ids = append(ids, a.id)
			}
			id := s.out.Emit(0, in.Type(), in.Op, in.Literal, ids...)
			if in.Type() != Void {
				r = virtualRef{virtualScalar, id}
			}
			if in.Op == Const && in.Type() == Int {
				if n, e := strconv.ParseInt(in.Literal, 10, 64); e == nil {
					s.constants[id] = n
				}
			}
		default:
			return bad, false
		}
		if r.kind != 0 {
			refs[in.ID] = r
		}
	}
	r := refs[f.Blocks[0].End.Value]
	return r, r.kind == virtualScalar || (s.boundary && depth > 0 && r.kind == virtualAggregate && s.objects[r.id].typ == f.Result() && f.Objects[f.Result()].Constructible) || (s.boundary && depth > 0 && r.kind == virtualManaged && nativeDirectReference(f, f.Result()))
}

// ReplacePrivateObjects is transactional and deliberately limited to linear
// scalar-returning callers. Escaping aliases, opaque calls, unsupported
// operations, depth/budget exhaustion and externally visible managed returns
// retain heap storage. Nested verified struct returns remain virtual.
func (f *Function) ReplacePrivateObjects(accessors map[string]*Function) *Function {
	if len(f.Blocks) != 1 || !ScalarType(f.Result()) || !f.HasManagedRoots() {
		return f
	}
	for _, t := range f.Params() {
		if !ScalarType(t) && !(knob.CompilerNativeAggregateRefs.Get() == "1" && ManagedType(t)) {
			return f
		}
	}
	boundary := knob.CompilerPrivateAggregateCalls.Get() == "1" || knob.CompilerNativeAggregateABI.Get() == "1"
	has := false
	for _, in := range f.Blocks[0].Instructions {
		if in.Op == ObjectNew || in.Op == ScalarObjectNew || in.Op == ArrayNew || in.Op == ClassNew || in.Op == MapNew || (boundary && in.Op == Call && accessors[in.Literal] != nil && f.Objects[in.Type()].Constructible) {
			has = true
			break
		}
	}
	if !has {
		return f
	}
	if e := f.VerifyFast(); e != nil {
		return f
	}
	out := f.newSameSignature()
	out.Signatures = f.Signatures
	out.Objects = f.Objects
	s := virtualState{out: out, constants: map[ValueID]int64{}, accessors: accessors, budget: 256, boundary: boundary}
	params := []virtualRef{}
	for i, t := range f.Params() {
		kind := virtualScalar
		if ManagedType(t) {
			kind = virtualManaged
			out.Emit(0, Void, Root, "", ValueID(i))
		}
		params = append(params, virtualRef{kind, ValueID(i)})
	}
	r, ok := s.execute(f, params, 0)
	if !ok || s.allocations == 0 {
		return f
	}
	out.Blocks[0].End = Terminator{Kind: "ret", Value: r.id}
	if e := out.VerifyFast(); e != nil {
		return f
	}
	return out
}
