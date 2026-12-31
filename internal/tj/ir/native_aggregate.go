package ir

import (
	"strings"

	"tjlang/internal/tj/knob"
)

// Native aggregate clones are internal-only. A flat struct parameter becomes
// its canonical field sequence. Optional managed components remain rooted;
// scalar returns and mutable copy-back use caller-owned typed output slots.
// The virtual containing-object pointer never crosses this boundary.
const nativeAggregatePrefix = "__tj_native_aggregate_"

func nativeAggregateSymbol(name string) bool { return strings.HasPrefix(name, nativeAggregatePrefix) }

func flatScalarFields(f *Function, typ Type) []ObjectField {
	schema := f.Objects[typ]
	if !schema.Constructible || len(schema.Fields) == 0 || len(schema.Fields) > 8 {
		return nil
	}
	for _, field := range schema.Fields {
		if !ScalarType(field.Type) {
			return nil
		}
	}
	return schema.Fields
}

// The reference extension only flattens input structs. Managed components
// remain normal traced pointers, never native output-slot payloads.
func nativeInputFields(f *Function, typ Type) []ObjectField {
	if fields := flatScalarFields(f, typ); len(fields) > 0 {
		return fields
	}
	if knob.CompilerNativeAggregateRefs.Get() != "1" {
		return nil
	}
	schema := f.Objects[typ]
	if !schema.Constructible || len(schema.Fields) == 0 || len(schema.Fields) > 8 {
		return nil
	}
	for _, field := range schema.Fields {
		if !ScalarType(field.Type) && !(ManagedType(field.Type) && f.validValueType(field.Type) && field.Type != Any && field.Type != Unit) {
			return nil
		}
	}
	return schema.Fields
}

// A non-flattened managed input retains its ordinary managed ABI. A
// constructible object that cannot be flattened is deliberately rejected.
func nativeDirectReference(f *Function, t Type) bool {
	return knob.CompilerNativeAggregateRefs.Get() == "1" && ManagedType(t) && t != Any && t != Unit && f.validValueType(t) && !f.Objects[t].Constructible
}

// Mutation is restricted to direct fields of flattened parameters. The
// caller must prove every aggregate argument has a distinct virtual identity.
// All potentially reentrant or throwing operations are excluded separately.
func nativeMutationParams(f *Function) []int {
	if knob.CompilerNativeAggregateMutation.Get() != "1" {
		return nil
	}
	var mutated []bool
	for _, b := range f.Blocks {
		for _, in := range b.Instructions {
			if in.Op != FieldWrite && in.Op != ScalarFieldWrite {
				continue
			}
			p := int(in.Args[0])
			if p < 0 || p >= f.ParamCount() || len(nativeInputFields(f, f.Param(p))) == 0 {
				return nil
			}
			if mutated == nil {
				mutated = make([]bool, f.ParamCount())
			}
			mutated[p] = true
		}
	}
	var result []int
	for i, yes := range mutated {
		if yes {
			result = append(result, i)
		}
	}
	return result
}

func nativeHasReferences(fields []ObjectField) bool {
	for _, field := range fields {
		if ManagedType(field.Type) {
			return true
		}
	}
	return false
}

// The result is stored first, followed by copy-back in parameter and
// field order. A scalar first field uses the return register when possible.
func nativeResultSlots(fields []ObjectField, directResult bool) int {
	if len(fields) > 0 {
		if nativeHasReferences(fields) {
			return len(fields)
		}
		return len(fields) - 1
	}
	if directResult {
		return 1
	}
	return 0
}

func nativeOutFields(f *Function, fields []ObjectField, mutations []int) []ObjectField {
	var out []ObjectField
	if len(fields) > 0 {
		out = fields[len(fields)-nativeResultSlots(fields, false):]
	} else if nativeDirectReference(f, f.Result()) {
		out = []ObjectField{{Name: "result", Type: f.Result()}}
	}
	if len(mutations) > 0 {
		out = out[:len(out):len(out)]
	}
	for _, p := range mutations {
		out = append(out, nativeInputFields(f, f.Param(p))...)
	}
	return out
}
func nativeVirtualFieldOK(v virtualRef, t Type) bool {
	if ManagedType(t) {
		return v.kind == virtualManaged
	}
	return v.kind == virtualBox
}
func nativeOutputStore(out *Function, b int, slot, value ValueID, typ Type) {
	op := Store
	if ManagedType(typ) {
		op = RootStore
	}
	out.Emit(b, Void, op, "", slot, value)
}
func nativeOutputLoad(out *Function, b int, slot ValueID, typ Type) virtualRef {
	if ManagedType(typ) {
		id := out.Emit(b, typ, RootLoad, "", slot)
		out.Emit(b, Void, Root, "", id)
		return virtualRef{virtualManaged, id}
	}
	return virtualRef{virtualBox, out.Emit(b, typ, Load, "", slot)}
}

// Plan once, in source order, before parallel rendering. The original ABI is
// preserved; name collisions and unsupported bodies simply decline a clone.
func NativeAggregateClones(candidates []*Function, signatures map[string]Signature, accessors map[string]*Function) []*Function {
	var clones []*Function
	for _, f := range candidates {
		if !ValidSymbol(f.Name) || nativeAggregateSymbol(f.Name) || len(f.Blocks) == 0 || len(f.Blocks) > 16 || f.Next > 256 {
			continue
		}
		name := nativeAggregatePrefix + f.Name
		if _, exists := signatures[name]; exists {
			continue
		}
		var types []Type
		var params []virtualRef
		var objects []virtualObject
		ok := true
		for _, t := range f.Params() {
			if ScalarType(t) {
				params = append(params, virtualRef{virtualScalar, ValueID(len(types))})
				types = append(types, t)
				continue
			}
			fields := nativeInputFields(f, t)
			if len(fields) == 0 {
				if nativeDirectReference(f, t) {
					params = append(params, virtualRef{virtualManaged, ValueID(len(types))})
					types = append(types, t)
					continue
				}
				ok = false
				break
			}
			obj := virtualObject{typ: t, stack: -1}
			for _, field := range fields {
				kind := virtualBox
				if ManagedType(field.Type) {
					kind = virtualManaged
				}
				obj.values = append(obj.values, virtualRef{kind, ValueID(len(types))})
				types = append(types, field.Type)
			}
			params = append(params, virtualRef{virtualAggregate, ValueID(len(objects))})
			objects = append(objects, obj)
		}
		fields := nativeInputFields(f, f.Result())
		directResult := nativeDirectReference(f, f.Result())
		if !ok || (len(objects) == 0 && len(fields) == 0) || (!ScalarType(f.Result()) && len(fields) == 0 && !directResult) || len(types) > 24 {
			continue
		}
		if err := f.VerifyFast(); err != nil {
			continue
		}
		hasRefs := false
		for _, t := range types {
			if ManagedType(t) {
				hasRefs = true
			}
		}
		mutations := nativeMutationParams(f)
		referenceResult := nativeHasReferences(fields)
		outFields := nativeOutFields(f, fields, mutations)
		if len(f.Blocks) > 1 {
			if !ScalarType(f.Result()) && !directResult {
				continue
			}
			outputs := len(types)
			for _, field := range outFields {
				types = append(types, NativeAggregateOutputType(field.Type))
			}
			resultType := f.Result()
			if directResult {
				resultType = Int
			}
			out := New(name, types, resultType)
			out.Objects = f.Objects
			out.Signatures = signatures
			valid := false
			if hasRefs || len(mutations) > 0 || directResult {
				valid = nativeAggregateStateCFG(f, out, params, objects, mutations, outputs)
			} else {
				valid = nativeAggregateCFG(f, out, params, objects)
			}
			if valid {
				out.nativeMutations = mutations
				out.nativeResultFields = fields
				out.nativeOutputFields = outFields
				signatures[name] = out.Signature
				accessors["@abi:"+f.Name] = out
				accessors[f.Name] = f
				clones = append(clones, out)
			}
			continue
		}
		if f.Next > 96 || f.Blocks[0].End.Kind != "ret" {
			continue
		}
		// Closed whitelist: reject capture, identity observation and opaque calls.
		// Optional reference reads and single-identity mutation have separate proofs.
		for _, in := range f.Blocks[0].Instructions {
			switch in.Op {
			case Root, Box, Const, Add, Sub, Mul, Neg, Not, Eq, Ne, Lt, Le, Gt, Ge, FieldRead, Poll, ObjectNew, ScalarObjectNew:
			case FieldWrite, ScalarFieldWrite:
				ok = ok && len(mutations) > 0
			case RuntimeCall, RawPacked:
				// The managed input is rooted, and len's raw ABI returns the
				// same scalar without creating a boxed result.
				ok = ok && hasRefs && in.Literal == "len" && len(mutations) == 0
			case Unbox, Widen, ArrayRead:
				ok = ok && hasRefs && len(mutations) == 0
			case StringNew:
				ok = ok && knob.CompilerNativeAggregateRefs.Get() == "1"
			default:
				ok = false
			}
		}
		if !ok {
			continue
		}
		ret := f.Result()
		if directResult {
			ret = Int
		}
		outputs := len(types)
		if len(fields) > 0 {
			ret = fields[0].Type
			if referenceResult {
				ret = Int
			}
		}
		for _, field := range outFields {
			types = append(types, NativeAggregateOutputType(field.Type))
		}
		out := New(name, types, ret)
		out.Objects = f.Objects
		out.Signatures = signatures
		for i, t := range types {
			if ManagedType(t) {
				out.Emit(0, Void, Root, "", ValueID(i))
			}
		}
		s := virtualState{out: out, objects: objects, constants: map[ValueID]int64{}, budget: 128, boundary: true}
		r, good := s.execute(f, params, 1)
		if !good {
			continue
		}
		if len(fields) > 0 {
			if r.kind != virtualAggregate || int(r.id) < len(objects) {
				continue
			} // fresh result, not an alias of an input
			obj := s.objects[r.id]
			if obj.typ != f.Result() || len(obj.values) != len(fields) {
				continue
			}
			for i, v := range obj.values {
				if !nativeVirtualFieldOK(v, fields[i].Type) {
					ok = false
					break
				}
			}
			if !ok {
				continue
			}
			start := 1
			if referenceResult {
				start = 0
			}
			for i, v := range obj.values[start:] {
				nativeOutputStore(out, 0, ValueID(outputs+i), v.id, fields[start+i].Type)
			}
			if referenceResult {
				r = virtualRef{virtualScalar, out.Emit(0, Int, Const, "0")}
			} else {
				r = virtualRef{virtualScalar, obj.values[0].id}
			}
		}
		if directResult {
			if r.kind != virtualManaged {
				continue
			}
			nativeOutputStore(out, 0, ValueID(outputs), r.id, f.Result())
			r = virtualRef{virtualScalar, out.Emit(0, Int, Const, "0")}
		}
		if r.kind != virtualScalar {
			continue
		}
		offset := outputs + nativeResultSlots(fields, directResult)
		for _, p := range mutations {
			obj := s.objects[params[p].id]
			inputFields := nativeInputFields(f, f.Param(p))
			for i, v := range obj.values {
				field := inputFields[i]
				if !nativeVirtualFieldOK(v, field.Type) {
					ok = false
					break
				}
				nativeOutputStore(out, 0, ValueID(offset), v.id, field.Type)
				offset++
			}
			if !ok {
				break
			}
		}
		if !ok {
			continue
		}
		out.Blocks[0].End = Terminator{Kind: "ret", Value: r.id}
		if err := out.VerifyFast(); err != nil {
			continue
		}
		out.nativeMutations = mutations
		out.nativeResultFields = fields
		out.nativeOutputFields = outFields
		signatures[name] = out.Signature
		accessors["@abi:"+f.Name] = out
		accessors[f.Name] = f
		clones = append(clones, out)
	}
	return clones
}

// Caller-side transfer uses scalar or independently rooted components. Return slots are initialized before
// the call and remain local to this frame; the clone verifier additionally
// requires every slot to be written before returning.
// Preflight before writing any instructions. An aliasing call can still use
// the ordinary virtual interpreter, which preserves shared object identity.
func nativeAliasConflict(clone *Function, args []virtualRef) bool {
	if clone == nil || len(clone.nativeMutations) == 0 {
		return false
	}
	for i, a := range args {
		if a.kind != virtualAggregate {
			continue
		}
		for _, b := range args[:i] {
			if b.kind == virtualAggregate && a.id == b.id {
				return true
			}
		}
	}
	return false
}

func (s *virtualState) nativeAggregateCall(target, clone *Function, args []virtualRef) (virtualRef, bool) {
	var operands []ValueID
	if len(args) != target.ParamCount() {
		return virtualRef{}, false
	}
	mutations := clone.nativeMutations
	for i := 0; i < target.ParamCount(); i++ {
		t := target.Param(i)
		a := args[i]
		if ScalarType(t) {
			if a.kind != virtualScalar {
				return virtualRef{}, false
			}
			operands = append(operands, a.id)
			continue
		}
		inputFields := nativeInputFields(target, t)
		if len(inputFields) == 0 && nativeDirectReference(target, t) {
			if a.kind != virtualManaged {
				return virtualRef{}, false
			}
			operands = append(operands, a.id)
			continue
		}
		if a.kind != virtualAggregate {
			return virtualRef{}, false
		}
		if len(mutations) > 0 {
			for _, prior := range args[:i] {
				if prior.kind == virtualAggregate && prior.id == a.id {
					return virtualRef{}, false
				}
			}
		}
		obj := s.objects[a.id]
		if obj.typ != t || len(obj.values) != len(inputFields) {
			return virtualRef{}, false
		}
		for j, v := range obj.values {
			if !nativeVirtualFieldOK(v, inputFields[j].Type) {
				return virtualRef{}, false
			}
			operands = append(operands, v.id)
		}
	}
	fields := clone.nativeResultFields
	outFields := clone.nativeOutputFields
	if len(operands)+len(outFields) != clone.ParamCount() {
		return virtualRef{}, false
	}
	var slots []ValueID
	for _, field := range outFields {
		t := field.Type
		var slot ValueID
		if ManagedType(t) {
			slot = s.out.Emit(0, RootSlotType(t), RootSlot, "")
			// Explicit initialization, plus verifier-proven write on every
			// callee return. The slot is already in the caller's GC frame.
			v := s.out.Emit(0, t, Null, "")
			s.out.Emit(0, Void, Root, "", v)
			s.out.Emit(0, Void, RootStore, "", slot, v)
		} else {
			slot = s.out.Emit(0, NativeOutputType(t), Alloca, "")
			zero := "0"
			if t == Float {
				zero = "0.0"
			}
			v := s.out.Emit(0, t, Const, zero)
			s.out.Emit(0, Void, Store, "", slot, v)
		}
		slots = append(slots, slot)
		operands = append(operands, slot)
	}
	s.poll()
	ret := s.out.Emit(0, clone.Result(), Call, clone.Name, operands...)
	// The reference results already reside in the caller's traced frame
	// before this poll, even if the callee allocated them itself.
	s.poll()
	directResult := nativeDirectReference(target, target.Result())
	resultSlots := nativeResultSlots(fields, directResult)
	offset := resultSlots
	for _, p := range mutations {
		obj := &s.objects[args[p].id]
		for i, field := range nativeInputFields(target, target.Param(p)) {
			obj.values[i] = nativeOutputLoad(s.out, 0, slots[offset], field.Type)
			offset++
		}
	}
	if directResult {
		return nativeOutputLoad(s.out, 0, slots[0], target.Result()), true
	}
	if len(fields) == 0 {
		return virtualRef{virtualScalar, ret}, true
	}
	obj := virtualObject{typ: target.Result(), stack: -1}
	if !nativeHasReferences(fields) {
		obj.values = append(obj.values, virtualRef{virtualBox, ret})
	}
	for i, slot := range slots[:resultSlots] {
		obj.values = append(obj.values, nativeOutputLoad(s.out, 0, slot, outFields[i].Type))
	}
	r := virtualRef{virtualAggregate, ValueID(len(s.objects))}
	s.objects = append(s.objects, obj)
	s.allocations++
	return r, true
}

// CFG leaf proof: all aggregate uses are direct reads of immutable input
// identities. Phi operands are mapped after planning every definition, so
// loop-carried scalar values retain their original SSA edges and polls.
func nativeAggregateCFG(f, out *Function, params []virtualRef, objects []virtualObject) bool {
	if !ScalarType(f.Result()) || len(objects) == 0 || len(f.Blocks) > 16 {
		return false
	}
	ids := make([]ValueID, f.Next)
	for i := range ids {
		ids[i] = -1
	}
	for i, p := range params {
		if p.kind == virtualScalar {
			ids[i] = p.id
		}
	}
	next := out.Next
	for _, b := range f.Blocks {
		if b.End.Kind != "ret" && b.End.Kind != "br" && b.End.Kind != "cond" {
			return false
		}
		for _, in := range b.Instructions {
			switch in.Op {
			case Root:
				if in.Args[0] >= ValueID(len(params)) || params[in.Args[0]].kind != virtualAggregate {
					return false
				}
				continue
			case FieldRead:
				if in.Args[0] >= ValueID(len(params)) || params[in.Args[0]].kind != virtualAggregate || !ScalarType(in.Type()) {
					return false
				}
				obj := objects[params[in.Args[0]].id]
				idx := -1
				for j, field := range f.Objects[obj.typ].Fields {
					if field.Name == in.Literal {
						idx = j
						break
					}
				}
				if idx < 0 {
					return false
				}
				ids[in.ID] = obj.values[idx].id
				next++ // preserved field-read poll
			case Const, Add, Sub, Mul, Neg, Not, Eq, Ne, Lt, Le, Gt, Ge, Phi, Poll, Alloca, Load, Store, IntToFloat:
				ids[in.ID] = next
				next++
			default:
				return false
			}
		}
	}
	for len(out.Blocks) < len(f.Blocks) {
		out.AddBlock()
	}
	for bi, b := range f.Blocks {
		for _, in := range b.Instructions {
			if in.Op == Root {
				continue
			}
			if in.Op == FieldRead {
				out.Emit(bi, Void, Poll, "")
				continue
			}
			args := make([]ValueID, len(in.Args))
			for j, a := range in.Args {
				if ids[a] < 0 {
					return false
				}
				args[j] = ids[a]
			}
			var id ValueID
			if in.Op == Phi {
				id = out.EmitPhi(bi, in.Type(), args, in.Incoming)
			} else {
				id = out.Emit(bi, in.Type(), in.Op, in.Literal, args...)
			}
			if id != ids[in.ID] {
				return false
			}
		}
		end := b.End
		if end.Kind != "br" {
			if ids[end.Value] < 0 {
				return false
			}
			end.Value = ids[end.Value]
		}
		out.Blocks[bi].End = end
	}
	err := out.VerifyFast()
	return err == nil
}

// Native CFG state is held in per-field local slots, not in the write-only
// caller output slots. Roots for incoming managed values precede every other
// instruction. Copy-back is performed on every return; only a closed,
// non-escaping, non-throwing body is admitted. Caller identity proof remains
// mandatory for every flattened parameter if any of them can be mutated.
func nativeAggregateStateCFG(f, out *Function, params []virtualRef, objects []virtualObject, mutations []int, outputs int) bool {
	directResult := nativeDirectReference(f, f.Result())
	if (!ScalarType(f.Result()) && !directResult) || len(objects) == 0 {
		return false
	}
	type fieldState struct {
		field       ObjectField
		input, slot ValueID
	}
	states := make([][]fieldState, len(params))
	ids := make([]ValueID, f.Next)
	for i := range ids {
		ids[i] = -1
	}
	for i := 0; i < outputs; i++ {
		if ManagedType(out.Param(i)) {
			out.Emit(0, Void, Root, "", ValueID(i))
		}
	}
	mutable := make([]bool, len(params))
	for _, p := range mutations {
		mutable[p] = true
	}
	for i, p := range params {
		if p.kind == virtualScalar || p.kind == virtualManaged {
			ids[i] = p.id
			continue
		}
		if p.kind != virtualAggregate {
			return false
		}
		obj := objects[p.id]
		fields := nativeInputFields(f, obj.typ)
		if len(fields) != len(obj.values) {
			return false
		}
		for j, field := range fields {
			fs := fieldState{field: field, input: obj.values[j].id, slot: -1}
			if mutable[i] {
				if ManagedType(field.Type) {
					fs.slot = out.Emit(0, RootSlotType(field.Type), RootSlot, "")
				} else {
					fs.slot = out.Emit(0, StackType(field.Type), Alloca, "")
				}
				nativeOutputStore(out, 0, fs.slot, fs.input, field.Type)
			}
			states[i] = append(states[i], fs)
		}
	}
	fieldAt := func(p ValueID, name string) (fieldState, bool) {
		if p < 0 || int(p) >= len(states) {
			return fieldState{}, false
		}
		for _, fs := range states[p] {
			if fs.field.Name == name {
				return fs, true
			}
		}
		return fieldState{}, false
	}
	// Copy-back is included in the dense ID plan so that phi edges may refer
	// to values defined by blocks later in the source's physical block order.
	next := out.Next
	boxes := make([]bool, f.Next)
	for _, b := range f.Blocks {
		if b.End.Kind != "ret" && b.End.Kind != "br" && b.End.Kind != "cond" {
			return false
		}
		for _, in := range b.Instructions {
			switch in.Op {
			case Root: // All admitted managed definitions have explicit roots below.
			case Box:
				a := in.Args[0]
				if ids[a] < 0 {
					return false
				}
				boxes[in.ID] = true
				ids[in.ID] = ids[a]
			case Unbox:
				a := in.Args[0]
				if !boxes[a] || ids[a] < 0 {
					return false
				}
				ids[in.ID] = ids[a]
			case FieldRead:
				fs, ok := fieldAt(in.Args[0], in.Literal)
				if !ok || fs.field.Type != in.Type() {
					return false
				}
				if fs.slot >= 0 {
					ids[in.ID] = next
					next += 2
				} else {
					ids[in.ID] = fs.input
					if !ManagedType(fs.field.Type) {
						next++
					}
				}
			case FieldWrite, ScalarFieldWrite:
				fs, ok := fieldAt(in.Args[0], in.Literal)
				if !ok || fs.slot < 0 {
					return false
				}
				if in.Op == FieldWrite && ScalarType(fs.field.Type) && !boxes[in.Args[1]] {
					return false
				}
				next += 2
			case StringNew:
				ids[in.ID] = next
				next += 2
			case Const, Add, Sub, Mul, Neg, Not, Eq, Ne, Lt, Le, Gt, Ge, Phi, Poll, Alloca, Load, Store, IntToFloat:
				ids[in.ID] = next
				next++
			default:
				return false
			}
		}
		if b.End.Kind == "ret" {
			if directResult {
				next += 2
			}
			for _, p := range mutations {
				for _, fs := range states[p] {
					next += 2
					if ManagedType(fs.field.Type) {
						next++
					}
				}
			}
		}
	}
	for len(out.Blocks) < len(f.Blocks) {
		out.AddBlock()
	}
	for bi, b := range f.Blocks {
		for _, in := range b.Instructions {
			switch in.Op {
			case Root, Box, Unbox:
				continue
			case FieldRead:
				fs, _ := fieldAt(in.Args[0], in.Literal)
				if fs.slot >= 0 {
					v := nativeOutputLoad(out, bi, fs.slot, fs.field.Type)
					if v.id != ids[in.ID] {
						return false
					}
				}
				if !ManagedType(fs.field.Type) {
					out.Emit(bi, Void, Poll, "")
				}
				continue
			case FieldWrite, ScalarFieldWrite:
				fs, _ := fieldAt(in.Args[0], in.Literal)
				v := ids[in.Args[1]]
				if v < 0 {
					return false
				}
				nativeOutputStore(out, bi, fs.slot, v, fs.field.Type)
				out.Emit(bi, Void, Poll, "")
				continue
			}
			args := make([]ValueID, len(in.Args))
			for j, a := range in.Args {
				if ids[a] < 0 {
					return false
				}
				args[j] = ids[a]
			}
			var id ValueID
			if in.Op == Phi {
				id = out.EmitPhi(bi, in.Type(), args, in.Incoming)
			} else {
				id = out.Emit(bi, in.Type(), in.Op, in.Literal, args...)
			}
			if in.Op == StringNew {
				out.Emit(bi, Void, Root, "", id)
			}
			if id != ids[in.ID] {
				return false
			}
		}
		end := b.End
		if end.Kind != "br" {
			if ids[end.Value] < 0 {
				return false
			}
			end.Value = ids[end.Value]
		}
		if end.Kind == "ret" {
			offset := ValueID(outputs)
			if directResult {
				nativeOutputStore(out, bi, offset, end.Value, f.Result())
				end.Value = out.Emit(bi, Int, Const, "0")
				offset++
			}
			for _, p := range mutations {
				for _, fs := range states[p] {
					v := nativeOutputLoad(out, bi, fs.slot, fs.field.Type)
					nativeOutputStore(out, bi, offset, v.id, fs.field.Type)
					offset++
				}
			}
		}
		out.Blocks[bi].End = end
	}
	if out.Next != next {
		return false
	}
	err := out.VerifyFast()
	return err == nil
}
