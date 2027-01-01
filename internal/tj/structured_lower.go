package tj

import (
	"fmt"
	"os"
	"strconv"
	"strings"

	"tjlang/internal/tj/ir"
	"tjlang/internal/tj/knob"
)

// Keep the native ABI for all supported signatures, including calls into the
// reference generator. A signature alone never proves purity or GC safety.
// Source type IDs are resolved once by the checker. The published pool is
// immutable during lowering; synthesized types not present in that pool use
// a private scratch arena rather than mutating shared worker metadata.
func structuredType(t string, objects map[ir.Type]ir.ObjectSchema, pool *sourceTypePool) ir.Type {
	if len(t) > 4096 {
		return ""
	}
	if pool != nil {
		if id := pool.bySpelling[t]; id != 0 {
			return structuredTypeID(pool, id, objects)
		}
	}
	// Scalar and nominal bridge for synthetic declarations.
	if !strings.HasPrefix(t, "[]") && !strings.HasPrefix(t, "map[") {
		return structuredAtomicType(t, objects)
	}
	scratch := sourceTypePool{}
	return structuredTypeID(&scratch, scratch.intern(t), objects)
}
func structuredAtomicType(t string, objects map[ir.Type]ir.ObjectSchema) ir.Type {
	if typ := ir.FixedType(t); typ != "" {
		return typ
	}
	if t == "Task" || t == "Error" {
		return ir.RuntimeType(t)
	}
	if strictGate(knob.CompilerExtendedTyped) {
		switch t {
		case "any", "bytes", "bytearray", "void":
			return ir.RuntimeType(t)
		}
	}
	if t == "string" {
		return ir.String
	}
	if typ := ir.ObjectType(t); typ != "" {
		if _, ok := objects[typ]; ok {
			return typ
		}
	}
	return ir.Type(nativeType(t))
}
func structuredTypeID(pool *sourceTypePool, id sourceTypeID, objects map[ir.Type]ir.ObjectSchema) ir.Type {
	node := pool.node(id)
	switch node.Kind {
	case sourceArray:
		return ir.ArrayType(structuredTypeID(pool, node.Element, objects))
	case sourceMap:
		return ir.TypedMap(structuredTypeID(pool, node.Key, objects), structuredTypeID(pool, node.Element, objects))
	case sourceInvalid:
		return ""
	default:
		return structuredAtomicType(pool.spelling(id), objects)
	}
}
func structuredSignatures(functions map[string]FnDecl, objects map[ir.Type]ir.ObjectSchema, pool *sourceTypePool) map[string]ir.Signature {
	out := map[string]ir.Signature{}
	var arena ir.SignatureArena
	for name, fn := range functions {
		result := structuredType(fn.Ret, objects, pool)
		if (name == "main" && (!strictGate(knob.CompilerExtendedTyped) || fn.Ret != "void")) || !ir.ValueType(result) || !ir.ValidSymbol(name) {
			continue
		}
		params := make([]ir.Type, len(fn.Params))
		valid := true
		for i, p := range fn.Params {
			params[i] = structuredType(p.Type, objects, pool)
			if !ir.ValueType(params[i]) {
				valid = false
				break
			}
		}
		if valid {
			out[name] = arena.New(params, result)
		}
	}
	return out
}

type scalarBinding struct {
	id   ir.ValueID
	typ  ir.Type
	slot bool
}
type scalarLoop struct{ exit, next int }
type structuredBuilder struct {
	fuse        bool
	sourceTypes *sourceTypePool
	f           *ir.Function
	signatures  map[string]ir.Signature
	handler     int
	handlers    map[int]int
}

func copyScalarBindings(in map[string]scalarBinding) map[string]scalarBinding {
	out := make(map[string]scalarBinding, len(in))
	for k, v := range in {
		out[k] = v
	}
	return out
}
func (g *structuredBuilder) branch(b, target int) {
	g.f.Blocks[b].End = ir.Terminator{Kind: "br", Targets: []int{target}}
}
func (g *structuredBuilder) cond(b int, v ir.ValueID, yes, no int) {
	g.f.Blocks[b].End = ir.Terminator{Kind: "cond", Value: v, Targets: []int{yes, no}}
}

func (g *structuredBuilder) storage(b int, v ir.ValueID, t ir.Type) ir.ValueID {
	if ir.ScalarType(t) {
		box := g.f.Emit(b, ir.BoxType(t), ir.Box, "", v)
		g.f.Emit(b, ir.Void, ir.Root, "", box)
		return box
	}
	return v
}

// Strict CLI builds use checked scalar storage by default. Keep legacy
// library/reference ablations opt-in and support an explicit boxed baseline.
func rawArraysEnabled() bool {
	mode := knob.CompilerUnboxedArrays.Get()
	return mode == "1" || (strictCLI && mode != "0")
}

// Strict typed constructors/writes avoid scalar boxes by default. The
// explicit zero setting remains an independent diagnostic ablation.
func scalarFieldEnabled(key knob.Key) bool {
	mode := key.Get()
	return mode == "1" || (strictCLI && mode != "0")
}
func rawIndexArray(elem ir.Type) bool {
	mode := knob.CompilerRawRefIndex.Get()
	return rawArraysEnabled() && (ir.ScalarType(elem) || (ir.ManagedType(elem) && mode != "0"))
}
func rawTypedArray(elem ir.Type) bool {
	return rawArraysEnabled() && ir.ScalarType(elem)
}
func (g *structuredBuilder) read(b int, t ir.Type, op ir.Op, literal string, args ...ir.ValueID) ir.ValueID {
	v := g.f.Emit(b, t, op, literal, args...)
	if ir.ManagedType(t) {
		g.f.Emit(b, ir.Void, ir.Root, "", v)
	}
	return v
}

// Contextual values use checked source types. Conversion is an explicit
// typed instruction, not a second evaluation through the boxed backend.
func (g *structuredBuilder) extendedExprAs(e Expr, bindings map[string]scalarBinding, block *int, depth int, want ir.Type) (ir.ValueID, ir.Type, bool) {
	if !strictGate(knob.CompilerExtendedTyped) {
		return g.expr(e, bindings, block, depth)
	}
	return g.exprAs(e, bindings, block, depth, want)
}
func (g *structuredBuilder) exprAs(e Expr, bindings map[string]scalarBinding, block *int, depth int, want ir.Type) (ir.ValueID, ir.Type, bool) {
	if depth > 64 {
		return 0, "", false
	}
	if ir.ValueType(want) {
		switch x := e.(type) {
		case Array:
			if strictGate(knob.CompilerExtendedTyped) && ir.ArrayElem(want) != "" && len(x.Items) <= 256 && (x.Type == "" || structuredType(x.Type, g.f.Objects, g.sourceTypes) == want) {
				args := make([]ir.ValueID, 0, len(x.Items))
				elem := ir.ArrayElem(want)
				for _, e := range x.Items {
					v, t, ok := g.exprAs(e, bindings, block, depth+1, elem)
					if !ok || t != elem {
						return 0, "", false
					}
					if rawTypedArray(elem) {
						args = append(args, v)
					} else {
						args = append(args, g.storage(*block, v, t))
					}
				}
				literal := ""
				if rawTypedArray(elem) {
					literal = "raw"
				}
				return g.read(*block, want, ir.ArrayNew, literal, args...), want, true
			}
			if len(x.Items) == 0 && ir.ArrayElem(want) != "" && (x.Type == "" || structuredType(x.Type, g.f.Objects, g.sourceTypes) == want) {
				literal := ""
				if rawTypedArray(ir.ArrayElem(want)) {
					literal = "raw"
				}
				return g.read(*block, want, ir.ArrayNew, literal), want, true
			}
		case MapLit:
			if strictGate(knob.CompilerExtendedTyped) && ir.MapElem(want) != "" && len(x.Keys) == len(x.Vals) && len(x.Keys) <= 128 {
				args := make([]ir.ValueID, 0, len(x.Keys)*2)
				kt, et := ir.MapKey(want), ir.MapElem(want)
				for i, e := range x.Keys {
					k, t, ok := g.exprAs(e, bindings, block, depth+1, kt)
					if !ok || t != kt {
						return 0, "", false
					}
					args = append(args, g.storage(*block, k, t))
					v, t, ok := g.exprAs(x.Vals[i], bindings, block, depth+1, et)
					if !ok || t != et {
						return 0, "", false
					}
					args = append(args, g.storage(*block, v, t))
				}
				return g.read(*block, want, ir.MapNew, "", args...), want, true
			}
			if len(x.Keys) == 0 && len(x.Vals) == 0 && ir.MapElem(want) != "" {
				return g.read(*block, want, ir.MapNew, ""), want, true
			}
		}
	}
	v, t, ok := g.expr(e, bindings, block, depth)
	if ok && t == ir.Int && want == ir.Float {
		return g.f.Emit(*block, ir.Float, ir.IntToFloat, "", v), ir.Float, true
	}
	if ok && strictGate(knob.CompilerExtendedTyped) && ir.CanUpcast(g.f.Objects, t, want) {
		return g.read(*block, want, ir.Widen, "", v), want, true
	}
	if ok && want == ir.Any && t != ir.Any {
		return g.read(*block, ir.Any, ir.Widen, "", g.storage(*block, v, t)), ir.Any, true
	}
	if ok && t == ir.Any && ir.ScalarType(want) {
		return g.f.Emit(*block, want, ir.Unbox, "", v), want, true
	}
	return v, t, ok
}

func (g *structuredBuilder) runtimeCall(name string, es []Expr, bindings map[string]scalarBinding, block *int, depth int) (ir.ValueID, ir.Type, bool) {
	sig, ok := ir.RuntimeSpec(name)
	if !ok {
		return 0, "", false
	}
	rt := ir.RuntimeType(sig.Result)
	if !ir.ValueType(rt) {
		return 0, "", false
	}
	if name == "bytearray" && len(es) == 0 {
		es = []Expr{Lit{V: int64(0)}}
	}
	if !ir.RuntimeVariadic(name) && len(es) != len(sig.Params) {
		return 0, "", false
	}
	if target, raw := ir.RawPackedSpec(name); target != "" && name != "len" && name != "sequenceLen" && ((name != "compilerFormatSpan" && name != "compilerIRFormat") || knob.CompilerRawFormatSpan.Get() != "0") && ((name != "compilerPackedPush" && name != "compilerPackedSet") || knob.CompilerRawWrites.Get() != "0") {
		args := []ir.ValueID{}
		types := []ir.Type{}
		for i, e := range es {
			want := ir.Type("")
			if ir.RawScalarCall(name) || name == "compilerFormatSpan" || name == "compilerIRFormat" {
				want = ir.RuntimeType(sig.Params[i])
			} else if i > 0 && sig.Params[i] != "any" {
				want = ir.Int
			}
			v, t, ok := g.exprAs(e, bindings, block, depth+1, want)
			if !ok {
				return 0, "", false
			}
			args = append(args, v)
			types = append(types, t)
		}
		if !ir.VerifyRawPacked(name, raw, types) {
			return 0, "", false
		}
		v := g.read(*block, raw, ir.RawPacked, name, args...)
		if raw == ir.BoxType(ir.Bool) {
			v = g.f.Emit(*block, ir.Bool, ir.Unbox, "", v)
			return v, ir.Bool, true
		}
		return v, raw, true
	}
	if name == "push" && len(es) == 2 && rawArraysEnabled() {
		a, at, ok := g.exprAs(es[0], bindings, block, depth+1, "")
		if !ok {
			return 0, "", false
		}
		elem := ir.ArrayElem(at)
		v, vt, ok := g.exprAs(es[1], bindings, block, depth+1, elem)
		if !ok || vt != elem {
			return 0, "", false
		}
		if ir.ScalarType(elem) {
			return g.read(*block, ir.Unit, ir.RawPacked, "arrayPushRaw_"+ir.Accessor(elem), a, v), ir.Unit, true
		}
		return g.read(*block, ir.Unit, ir.RuntimeCall, "push", a, g.storage(*block, v, vt)), ir.Unit, true
	}
	args := make([]ir.ValueID, 0, len(es))
	types := make([]ir.Type, 0, len(es))
	rawMap := ""
	for i, e := range es {
		want := ir.RuntimeOperandType(name, types, i)
		v, t, ok := g.exprAs(e, bindings, block, depth+1, want)
		if !ok || !ir.ValueType(t) {
			return 0, "", false
		}
		if ir.FixedWidth(t) > 0 {
			if name != "print" && name != "println" && name != "printError" && name != "toString" {
				return 0, "", false
			}
			v = g.read(*block, ir.String, ir.FixedText, "", v)
			t = ir.String
			if name == "toString" {
				return v, t, true
			}
		}
		if i == 0 {
			rawMap = ir.RawMapCall(name, t)
		}
		if rawMap != "" {
			args = append(args, v)
			types = append(types, t)
		} else {
			args = append(args, g.storage(*block, v, t))
			types = append(types, ir.StorageType(t))
		}
	}
	if rawMap != "" {
		_, raw := ir.RawPackedSpec(rawMap)
		if !ir.VerifyRawPacked(rawMap, raw, types) {
			return 0, "", false
		}
		v := g.read(*block, raw, ir.RawPacked, rawMap, args...)
		if raw == ir.BoxType(ir.Bool) {
			return g.f.Emit(*block, ir.Bool, ir.Unbox, "", v), ir.Bool, true
		}
		return v, raw, true
	}
	rt = ir.RuntimeResult(name, types)
	boxed := ir.StorageType(rt)
	if !ir.VerifyRuntimeCall(name, boxed, types) {
		return 0, "", false
	}
	if (name == "len" || name == "sequenceLen") && ir.VerifyRawPacked(name, rt, types) {
		return g.read(*block, rt, ir.RawPacked, name, args...), rt, true
	}
	v := g.read(*block, boxed, ir.RuntimeCall, name, args...)
	if ir.ScalarType(rt) {
		v = g.f.Emit(*block, rt, ir.Unbox, "", v)
	}
	return v, rt, true
}

// Expression lowering carries the current block because short-circuit
// operators create branches and an edge-sensitive phi at the join.
func (g *structuredBuilder) expr(e Expr, bindings map[string]scalarBinding, block *int, depth int) (ir.ValueID, ir.Type, bool) {
	bad := func() (ir.ValueID, ir.Type, bool) { return 0, "", false }
	if depth > 64 {
		return bad()
	}
	f := g.f
	switch x := e.(type) {
	case Lit:
		switch v := x.V.(type) {
		case string:
			if len(v) > 65536 || (!strictGate(knob.CompilerExtendedTyped) && (len(v) > 4096 || strings.ContainsRune(v, 0))) {
				return bad()
			}
			return g.read(*block, ir.String, ir.StringNew, v), ir.String, true
		case int64:
			return f.Emit(*block, ir.Int, ir.Const, strconv.FormatInt(v, 10)), ir.Int, true
		case float64:
			return f.Emit(*block, ir.Float, ir.Const, llvmFloatLiteral(v)), ir.Float, true
		case bool:
			lit := "0"
			if v {
				lit = "1"
			}
			return f.Emit(*block, ir.Bool, ir.Const, lit), ir.Bool, true
		}
	case Name:
		if v, ok := structuredBinding(bindings, x); ok {
			if v.slot {
				if ir.ManagedType(v.typ) {
					return g.read(*block, v.typ, ir.RootLoad, "", v.id), v.typ, true
				}
				return f.Emit(*block, v.typ, ir.Load, "", v.id), v.typ, true
			}
			return v.id, v.typ, true
		}
	case Unary:
		a, t, ok := g.expr(x.X, bindings, block, depth+1)
		if !ok {
			return bad()
		}
		if x.Op == numericMapKeyCast && t == ir.Int {
			return f.Emit(*block, ir.Float, ir.IntToFloat, "", a), ir.Float, true
		}
		if ir.FixedWidth(t) > 0 {
			if x.Op == "+" {
				return a, t, true
			}
			if x.Op == "-" || x.Op == "~" {
				lit, op := "0", "-"
				if x.Op == "~" {
					lit = "-1"
					op = "^"
				}
				raw := f.Emit(*block, ir.Int, ir.Const, lit)
				v := f.Emit(*block, t, ir.IntegerCast, "", raw)
				result, _ := g.fixedBinary(block, t, op, v, a, false)
				return result, t, true
			}
			return bad()
		}
		if x.Op == "~" && t == ir.Int {
			all := f.Emit(*block, ir.Int, ir.Const, "-1")
			return f.Emit(*block, ir.Int, ir.BitXor, "", a, all), ir.Int, true
		}
		if x.Op == "!" && t == ir.Bool {
			return f.Emit(*block, t, ir.Not, "", a), t, true
		}
		if t != ir.Int && t != ir.Float {
			return bad()
		}
		if x.Op == "+" {
			return a, t, true
		}
		if x.Op == "-" {
			return f.Emit(*block, t, ir.Neg, "", a), t, true
		}
	case Binary:
		if g.fuse && x.Op == "+" {
			if left, ok := x.L.(Binary); ok && left.Op == "+" && immutableLeaf(left.L, bindings, ir.String) && immutableLeaf(left.R, bindings, ir.String) && immutableLeaf(x.R, bindings, ir.String) {
				return g.concat3([]Expr{left.L, left.R, x.R}, bindings, block, depth, ir.String, "concat3String")
			}
		}
		if x.Op == "&&" || x.Op == "||" {
			a, t, ok := g.expr(x.L, bindings, block, depth+1)
			if !ok || t != ir.Bool {
				return bad()
			}
			left := *block
			rhs := g.addBlock()
			join := g.addBlock()
			if x.Op == "&&" {
				g.cond(left, a, rhs, join)
			} else {
				g.cond(left, a, join, rhs)
			}
			*block = rhs
			c, ct, ok := g.expr(x.R, bindings, block, depth+1)
			if !ok || ct != ir.Bool {
				return bad()
			}
			right := *block
			g.branch(right, join)
			*block = join
			return f.EmitPhi(join, ir.Bool, []ir.ValueID{a, c}, []int{left, right}), ir.Bool, true
		}
		if isBitwiseBinary(x.Op) {
			a, at, ok := g.expr(x.L, bindings, block, depth+1)
			if !ok {
				return bad()
			}
			c, ct, ok := g.expr(x.R, bindings, block, depth+1)
			if !ok {
				return bad()
			}
			if ir.FixedWidth(at) > 0 {
				v, t := g.fixedBinary(block, at, x.Op, a, c, fixedLiteralShift(x.R, at))
				return v, t, true
			}
			if at != ir.Int || ct != ir.Int {
				return bad()
			}
			return g.bitwise(block, x.Op, a, c, validLiteralShift(x.R)), ir.Int, true
		}
		ops := map[string]ir.Op{"+": ir.Add, "-": ir.Sub, "*": ir.Mul, "/": ir.Div, "%": ir.Rem, "==": ir.Eq, "!=": ir.Ne, "<": ir.Lt, "<=": ir.Le, ">": ir.Gt, ">=": ir.Ge}
		op, ok := ops[x.Op]
		if !ok {
			return bad()
		}
		a, at, ok := g.expr(x.L, bindings, block, depth+1)
		if !ok {
			return bad()
		}
		if ir.FixedWidth(at) > 0 {
			c, ct, ok := g.expr(x.R, bindings, block, depth+1)
			if !ok || ct != at {
				return bad()
			}
			v, t := g.fixedBinary(block, at, x.Op, a, c, false)
			return v, t, true
		}
		if strictGate(knob.CompilerExtendedTyped) && (op == ir.Eq || op == ir.Ne) {
			c, ct, ok := g.expr(x.R, bindings, block, depth+1)
			if !ok || !ir.ValueType(at) || !ir.ValueType(ct) {
				return bad()
			}
			if at == ct && ir.ScalarType(at) {
				return f.Emit(*block, ir.Bool, op, "", a, c), ir.Bool, true
			}
			operator := ir.DynamicEq
			if at == ir.String && ct == ir.String {
				operator = ir.StringBinary
			}
			a = g.storage(*block, a, at)
			c = g.storage(*block, c, ct)
			v := g.read(*block, ir.BoxType(ir.Bool), operator, x.Op, a, c)
			return f.Emit(*block, ir.Bool, ir.Unbox, "", v), ir.Bool, true
		}
		if at == ir.String && strictGate(knob.CompilerExtendedTyped) {
			c, ct, ok := g.expr(x.R, bindings, block, depth+1)
			typ := ir.StringBinaryType(x.Op)
			if !ok || ct != ir.String || typ == "" {
				return bad()
			}
			v := g.read(*block, typ, ir.StringBinary, x.Op, a, c)
			if typ == ir.BoxType(ir.Bool) {
				return f.Emit(*block, ir.Bool, ir.Unbox, "", v), ir.Bool, true
			}
			return v, typ, true
		}
		if !ir.ScalarType(at) {
			return bad()
		}
		c, ct, ok := g.expr(x.R, bindings, block, depth+1)
		if !ok {
			return bad()
		}
		if strictGate(knob.CompilerExtendedTyped) && op != ir.Rem {
			if at == ir.Int && ct == ir.Float {
				a = f.Emit(*block, ir.Float, ir.IntToFloat, "", a)
				at = ir.Float
			} else if at == ir.Float && ct == ir.Int {
				c = f.Emit(*block, ir.Float, ir.IntToFloat, "", c)
				ct = ir.Float
			}
		}
		if ct != at {
			return bad()
		}

		t := at
		if ir.IsCompare(op) {
			if at == ir.Bool && op != ir.Eq && op != ir.Ne {
				return bad()
			}
			t = ir.Bool
		} else if at == ir.Bool || (op == ir.Rem && at != ir.Int) {
			return bad()
		}
		return f.Emit(*block, t, op, "", a, c), t, true
	case Array:
		if len(x.Items) > 32 {
			return bad()
		}
		args := make([]ir.ValueID, 0, len(x.Items))
		var elem ir.Type
		if len(x.Items) == 0 {
			elem = ir.ArrayElem(structuredType(x.Type, f.Objects, g.sourceTypes))
			if !ir.ValueType(elem) {
				return bad()
			}
		}
		if strictGate(knob.CompilerExtendedTyped) && x.Type != "" {
			elem = ir.ArrayElem(structuredType(x.Type, f.Objects, g.sourceTypes))
		}
		for _, item := range x.Items {
			v, t, ok := g.extendedExprAs(item, bindings, block, depth+1, elem)
			if !ok || !ir.ValueType(t) || (elem != "" && t != elem) {
				return bad()
			}
			elem = t
			if rawTypedArray(elem) {
				args = append(args, v)
			} else {
				args = append(args, g.storage(*block, v, t))
			}
		}
		t := ir.ArrayType(elem)
		literal := ""
		if rawTypedArray(elem) {
			literal = "raw"
		}
		v := f.Emit(*block, t, ir.ArrayNew, literal, args...)
		f.Emit(*block, ir.Void, ir.Root, "", v)
		return v, t, true
	case StructLit:
		t := ir.ObjectType(x.Type)
		schema, ok := f.Objects[t]
		if !ok || !schema.Constructible || len(x.Fields) != len(schema.Fields) || len(schema.Fields) > structuredObjectLimit() {
			return bad()
		}
		args := []ir.ValueID{}
		op := ir.ObjectNew
		if scalarFieldEnabled(knob.CompilerScalarConstructorIR) {
			for _, field := range schema.Fields {
				if ir.ScalarType(field.Type) {
					op = ir.ScalarObjectNew
					break
				}
			}
		}
		for _, field := range schema.Fields {
			e, ok := x.Fields[field.Name]
			if !ok {
				return bad()
			}
			v, vt, ok := g.extendedExprAs(e, bindings, block, depth+1, field.Type)
			if !ok || vt != field.Type {
				return bad()
			}
			if op == ir.ScalarObjectNew && ir.ScalarType(vt) {
				args = append(args, v)
			} else {
				args = append(args, g.storage(*block, v, vt))
			}
		}
		v := f.Emit(*block, t, op, "", args...)
		f.Emit(*block, ir.Void, ir.Root, "", v)
		return v, t, true
	case Field:
		obj, t, ok := g.expr(x.X, bindings, block, depth+1)
		ft := f.FieldType(t, x.N)
		if !ok || !ir.ValueType(ft) {
			return bad()
		}
		return g.read(*block, ft, ir.FieldRead, x.N, obj), ft, true
	case MapLit:
		if len(x.Keys) == 0 || len(x.Keys) > 32 || len(x.Keys) != len(x.Vals) {
			return bad()
		}
		args := []ir.ValueID{}
		var elem, keyType ir.Type
		for i, k := range x.Keys {
			key, kt, ok := g.expr(k, bindings, block, depth+1)
			if !ok || !ir.KeyType(kt) || (keyType != "" && keyType != kt) {
				return bad()
			}
			keyType = kt
			kb := g.storage(*block, key, kt)
			v, vt, ok := g.expr(x.Vals[i], bindings, block, depth+1)
			if !ok || !ir.ValueType(vt) || (elem != "" && elem != vt) {
				return bad()
			}
			elem = vt
			vb := g.storage(*block, v, vt)
			args = append(args, kb, vb)
		}
		t := ir.TypedMap(keyType, elem)
		v := f.Emit(*block, t, ir.MapNew, "", args...)
		f.Emit(*block, ir.Void, ir.Root, "", v)
		return v, t, true
	case Index:
		a, t, ok := g.expr(x.X, bindings, block, depth+1)
		elem, keyType := ir.ArrayElem(t), ir.Int
		if strictGate(knob.CompilerExtendedTyped) {
			elem = ir.SequenceElem(t)
		}
		op := ir.ArrayRead
		if elem == "" {
			elem, keyType = ir.MapElem(t), ir.MapKey(t)
			op = ir.MapRead
		}
		if !ok || elem == "" {
			return bad()
		}
		v, vt, ok := g.extendedExprAs(checkedIndexKey(x), bindings, block, depth+1, keyType)
		if !ok || vt != keyType {
			return bad()
		}
		if op == ir.ArrayRead && ir.RawIndexable(t, elem) && rawIndexArray(elem) {
			return g.read(*block, elem, op, "raw", a, v), elem, true
		}
		box := g.storage(*block, v, vt)
		return g.read(*block, elem, op, "", a, box), elem, true
	case Call:
		if g.fuse && strictGate(knob.CompilerExtendedTyped) {
			if field, ok := x.F.(Field); ok && field.N == "decode" && len(x.Args) == 0 {
				if es := sliceOperands(field.X, bindings, g.signatures); es != nil {
					args := make([]ir.ValueID, 0, 3)
					for i, e := range es {
						want := ir.Int
						if i == 0 {
							want = ir.Bytes
						}
						v, typ, ok := g.exprAs(e, bindings, block, depth+1, want)
						if !ok || typ != want {
							return bad()
						}
						args = append(args, v)
					}
					return g.read(*block, ir.String, ir.RawPacked, "sliceDecode", args...), ir.String, true
				}
			}
			if field, ok := x.F.(Field); ok && field.N == "concat" && len(x.Args) == 1 && immutableLeaf(x.Args[0], bindings, ir.Bytes) {
				if inner, ok := field.X.(Call); ok && len(inner.Args) == 1 {
					if source, ok := inner.F.(Field); ok && source.N == "concat" && immutableLeaf(source.X, bindings, ir.Bytes) && immutableLeaf(inner.Args[0], bindings, ir.Bytes) {
						return g.concat3([]Expr{source.X, inner.Args[0], x.Args[0]}, bindings, block, depth, ir.Bytes, "concat3Bytes")
					}
				}
			}
		}
		if strictGate(knob.CompilerExtendedTyped) {
			if n, ok := x.F.(Name); ok {
				if dest := ir.FixedType(n.S); dest != "" || n.S == "int" || n.S == "int64" {
					if len(x.Args) != 1 {
						return bad()
					}
					a, at, ok := g.expr(x.Args[0], bindings, block, depth+1)
					if !ok || ir.IntegerWidth(at) == 0 {
						return bad()
					}
					if dest == "" {
						dest = ir.Int
					}
					if at == dest {
						return a, at, true
					}
					return f.Emit(*block, dest, ir.IntegerCast, "", a), dest, true
				}
				if n.S == "ffiHandler" && len(x.Args) == 1 {
					target, ok := x.Args[0].(Name)
					if !ok {
						return bad()
					}
					sig, ok := g.signatures[target.S]
					if !ok || sig.ParamCount() != 1 || sig.Param(0) != ir.ArrayType(ir.Any) || sig.Result() != ir.Any {
						return bad()
					}
					return g.read(*block, ir.Any, ir.FFIHandler, target.S), ir.Any, true
				}
				if n.S == "spawn" && len(x.Args) == 2 {
					worker, ok := x.Args[0].(Name)
					if !ok {
						return bad()
					}
					sig, ok := g.signatures[worker.S]
					if !ok || sig.ParamCount() != 1 || sig.Result() != ir.Int {
						return bad()
					}
					v, t, ok := g.exprAs(x.Args[1], bindings, block, depth+1, sig.Param(0))
					if !ok || t != sig.Param(0) {
						return bad()
					}
					v = g.read(*block, ir.Task, ir.TaskSpawn, worker.S, g.storage(*block, v, t))
					return v, ir.Task, true
				}
				if n.S == "asType" && len(x.Args) == 2 {
					target, ok := concreteTypeLiteral(x.Args[1])
					if !ok {
						return bad()
					}
					typ := structuredType(target, f.Objects, g.sourceTypes)
					if !ir.ValueType(typ) {
						return bad()
					}
					a, at, ok := g.expr(x.Args[0], bindings, block, depth+1)
					if !ok {
						return bad()
					}
					a = g.storage(*block, a, at)
					name := g.read(*block, ir.String, ir.StringNew, target)
					v := g.read(*block, ir.StorageType(typ), ir.TypeCast, "", a, name)
					if ir.ScalarType(typ) {
						v = f.Emit(*block, typ, ir.Unbox, "", v)
					}
					return v, typ, true
				}
				if _, user := g.signatures[n.S]; !user || !collectionCallName(n.S) {
					if _, found := ir.RuntimeSpec(n.S); found {
						return g.runtimeCall(n.S, x.Args, bindings, block, depth)
					}
				}
			}
		}
		if field, ok := x.F.(Field); ok {
			if strictGate(knob.CompilerExtendedTyped) {
				if name, ok := field.X.(Name); ok && name.S == "bytes" && field.N == "fromhex" {
					return g.runtimeCall("bytesFromHex", x.Args, bindings, block, depth)
				}
			}
			var obj ir.ValueID
			var t ir.Type
			var ok bool
			super := strictGate(knob.CompilerExtendedTyped) && superReceiver(field.X)
			if super {
				obj, t, ok = g.expr(Name{S: "self"}, bindings, block, depth+1)
				if !ok {
					return bad()
				}
				parent := f.Objects[t].Parent
				if !ir.CanUpcast(f.Objects, t, parent) {
					return bad()
				}
				obj = g.read(*block, parent, ir.Widen, "", obj)
				t = parent
				if field.N == "init" {
					schema := f.Objects[t]
					if !schema.ClassConstructible || schema.Init.Symbol == "" || schema.Init.ParamCount() != len(x.Args) {
						return bad()
					}
					args := []ir.ValueID{obj}
					for i, a := range x.Args {
						v, vt, ok := g.exprAs(a, bindings, block, depth+1, schema.Init.Param(i))
						if !ok || vt != schema.Init.Param(i) {
							return bad()
						}
						args = append(args, v)
					}
					f.Emit(*block, ir.Void, ir.ClassInit, "", args...)
					return g.read(*block, ir.Unit, ir.Null, ""), ir.Unit, true
				}
			} else {
				if n, yes := field.X.(Name); yes && strictGate(knob.CompilerExtendedTyped) {
					if _, local := structuredBinding(bindings, n); !local {
						if method, found := f.Objects[ir.ObjectType(n.S)].StaticMethods[field.N]; found {
							if method.ParamCount() != len(x.Args) {
								return bad()
							}
							args := []ir.ValueID{}
							for i, a := range x.Args {
								v, vt, ok := g.exprAs(a, bindings, block, depth+1, method.Param(i))
								if !ok || vt != method.Param(i) {
									return bad()
								}
								args = append(args, v)
							}
							return g.read(*block, method.Result(), ir.Call, method.Symbol, args...), method.Result(), true
						}
					}
				}
				obj, t, ok = g.expr(field.X, bindings, block, depth+1)
			}
			if !ok {
				return bad()
			}
			if strictGate(knob.CompilerExtendedTyped) {
				key := string(t) + "." + field.N
				if g.fuse && key == "bytearray.extend" && len(x.Args) == 1 {
					if es := sliceOperands(x.Args[0], bindings, g.signatures); es != nil {
						args := []ir.ValueID{obj}
						for i, e := range es {
							want := ir.Int
							if i == 0 {
								want = ir.Bytes
							}
							v, typ, ok := g.exprAs(e, bindings, block, depth+1, want)
							if !ok || typ != want {
								return bad()
							}
							args = append(args, v)
						}
						v := g.read(*block, ir.BoxType(ir.Bool), ir.RawPacked, "bufferExtendSlice", args...)
						return f.Emit(*block, ir.Bool, ir.Unbox, "", v), ir.Bool, true
					}
				}
				if ir.ArrayElem(t) != "" && (field.N == "pop" || field.N == "removeAt") {
					key = field.N
				}
				if spec, found := ir.RuntimeSpec(key); found {
					if len(spec.Params) != len(x.Args)+1 {
						return bad()
					}
					args := []ir.ValueID{g.storage(*block, obj, t)}
					types := []ir.Type{ir.StorageType(t)}
					for i, a := range x.Args {
						v, vt, ok := g.exprAs(a, bindings, block, depth+1, ir.RuntimeType(spec.Params[i+1]))
						if !ok {
							return bad()
						}
						if ir.RawScalarCall(key) {
							args = append(args, v)
							types = append(types, vt)
						} else {
							args = append(args, g.storage(*block, v, vt))
							types = append(types, ir.StorageType(vt))
						}
					}
					if ir.RawScalarCall(key) {
						_, raw := ir.RawPackedSpec(key)
						if !ir.VerifyRawPacked(key, raw, types) {
							return bad()
						}
						v := g.read(*block, raw, ir.RawPacked, key, args...)
						if raw == ir.BoxType(ir.Bool) {
							return f.Emit(*block, ir.Bool, ir.Unbox, "", v), ir.Bool, true
						}
						return v, raw, true
					}
					rt := ir.RuntimeResult(key, types)
					boxed := ir.StorageType(rt)
					if !ir.VerifyRuntimeCall(key, boxed, types) {
						return bad()
					}
					v := g.read(*block, boxed, ir.RuntimeCall, key, args...)
					if ir.ScalarType(rt) {
						v = f.Emit(*block, rt, ir.Unbox, "", v)
					}
					return v, rt, true
				}
			}
			methodName := field.N
			if super {
				if _, exists := f.Objects[t].Methods[directMethodPrefix+methodName]; exists {
					methodName = directMethodPrefix + methodName
				}
			}
			method, ok := f.Objects[t].Methods[methodName]
			if !ok || len(x.Args) != method.ParamCount() {
				return bad()
			}
			args := []ir.ValueID{obj}
			for i, a := range x.Args {
				v, vt, ok := g.exprAs(a, bindings, block, depth+1, method.Param(i))
				if !ok || vt != method.Param(i) {
					return bad()
				}
				args = append(args, v)
			}
			v := f.Emit(*block, method.Result(), ir.MethodCall, methodName, args...)
			if ir.ManagedType(method.Result()) {
				f.Emit(*block, ir.Void, ir.Root, "", v)
			}
			return v, method.Result(), true
		}
		n, ok := x.F.(Name)
		if !ok {
			return bad()
		}
		if typ := ir.ObjectType(n.S); typ != "" {
			if schema, found := f.Objects[typ]; found && !schema.Constructible {
				if !schema.ClassConstructible || len(x.Args) != schema.Init.ParamCount() {
					return bad()
				}
				fields := []ir.ValueID{}
				// A class's default null values are immutable. Share only within
				// this construction; do not introduce a global GC singleton.
				shareNull := knob.CompilerClassNullReuse.Get() == "1"
				for range schema.Fields {
					if shareNull && len(fields) != 0 {
						fields = append(fields, fields[0])
						continue
					}
					v := f.Emit(*block, ir.NullBox, ir.Null, "")
					f.Emit(*block, ir.Void, ir.Root, "", v)
					fields = append(fields, v)
				}
				obj := f.Emit(*block, typ, ir.ClassNew, "", fields...)
				f.Emit(*block, ir.Void, ir.Root, "", obj)
				if schema.Init.Symbol != "" {
					args := []ir.ValueID{obj}
					for i, a := range x.Args {
						v, vt, ok := g.exprAs(a, bindings, block, depth+1, schema.Init.Param(i))
						if !ok || vt != schema.Init.Param(i) {
							return bad()
						}
						args = append(args, v)
					}
					f.Emit(*block, ir.Void, ir.ClassInit, "", args...)
				}
				return obj, typ, true
			}
		}
		sig, ok := g.signatures[n.S]
		if !ok || len(x.Args) != sig.ParamCount() {
			return bad()
		}
		args := make([]ir.ValueID, len(x.Args))
		for i, a := range x.Args {
			v, t, ok := g.exprAs(a, bindings, block, depth+1, sig.Param(i))
			if !ok || t != sig.Param(i) {
				return bad()
			}
			args[i] = v
		}
		v := f.Emit(*block, sig.Result(), ir.Call, n.S, args...)
		if ir.ManagedType(sig.Result()) {
			f.Emit(*block, ir.Void, ir.Root, "", v)
		}
		return v, sig.Result(), true
	}
	return bad()
}

// Prefer the checked identity where present, while preserving the existing
// structured-path eligibility rules and textual fallback for shared nodes.
func structuredBinding(bindings map[string]scalarBinding, name Name) (scalarBinding, bool) {
	if key := symbolKey(name.Binding); key != "" {
		b, ok := bindings[key]
		return b, ok
	}
	b, ok := bindings[name.S]
	return b, ok
}

func (g *structuredBuilder) declare(bindings map[string]scalarBinding, b int, name string, t ir.Type, v ir.ValueID, mutable bool, ref *int) bool {
	key := symbolKey(ref)
	_, sameName := bindings[name]
	_, sameID := bindings[key]
	if (sameName && key == "") || sameID || !ir.ValueType(t) || (mutable && ir.ManagedType(t) && knob.CompilerTypedMutable.Get() == "0") {
		return false
	}
	if mutable {
		var slot ir.ValueID
		if ir.ManagedType(t) {
			slot = g.f.Emit(0, ir.RootSlotType(t), ir.RootSlot, "")
			g.f.Emit(b, ir.Void, ir.RootStore, "", slot, v)
		} else {
			slot = g.f.Emit(0, ir.StackType(t), ir.Alloca, "")
			g.f.Emit(b, ir.Void, ir.Store, "", slot, v)
		}
		bindings[name] = scalarBinding{slot, t, true}
	} else {
		bindings[name] = scalarBinding{v, t, false}
	}
	if key := symbolKey(ref); key != "" {
		bindings[key] = bindings[name]
	}
	return true
}

// A negative current block denotes a terminated path. Lexical branches and
// loops copy bindings, while mutable outer variables share typed stack slots.
// Hoist fixed-size allocas to entry; stores stay at the declaration site.
// Apply the source compound-assignment operation after evaluating the RHS.
// Aggregate reads/writes use exactly the original receiver and key values.
func (g *structuredBuilder) compound(block *int, typ ir.Type, old, value ir.ValueID, op string, literalShift bool) (ir.ValueID, bool) {
	b := *block
	if isBitwiseAssignment(op) {
		if typ != ir.Int {
			return 0, false
		}
		return g.bitwise(block, strings.TrimSuffix(op, "="), old, value, literalShift), true
	}
	if typ == ir.String && op == "+=" {
		return g.read(b, typ, ir.StringBinary, "+", old, value), true
	}
	code := map[string]ir.Op{"+=": ir.Add, "++": ir.Add, "-=": ir.Sub, "--": ir.Sub, "*=": ir.Mul, "/=": ir.Div, "%=": ir.Rem}[op]
	if code == 0 || (typ != ir.Int && typ != ir.Float) || (code == ir.Rem && typ != ir.Int) {
		return 0, false
	}
	return g.f.Emit(b, typ, code, "", old, value), true
}
func (g *structuredBuilder) statements(body []Stmt, bindings map[string]scalarBinding, b, depth int, loop *scalarLoop) (int, bool) {
	if depth > structuredStatementDepth() || len(body) > structuredBodyLimit() || len(g.f.Blocks) > structuredBlockLimit() {
		return 0, false
	}
	f := g.f
	for _, st := range body {
		if b < 0 {
			break
		}
		switch s := st.(type) {
		case VarDecl:
			var v ir.ValueID
			var t ir.Type
			var ok bool
			if s.Value == nil {
				// Scalar declarations without initializers use the VM default value.
				// Managed defaults remain restricted to generated finally slots.
				t = structuredType(s.Type, f.Objects, g.sourceTypes)
				finallySlot := strings.HasPrefix(s.Name, "__tj_local_finally_") && strings.HasSuffix(s.Name, "_result")
				if !strictGate(knob.CompilerExtendedTyped) || !s.Mutable || (!ir.ScalarType(t) && !(finallySlot && ir.ValueType(t))) {
					return 0, false
				}
				if ir.ManagedType(t) {
					v = g.read(b, t, ir.Null, "")
				} else {
					literal := "0"
					if t == ir.Float {
						literal = llvmFloatLiteral(0)
					}
					v = f.Emit(b, t, ir.Const, literal)
				}
				ok = true
			} else {
				v, t, ok = g.exprAs(s.Value, bindings, &b, 0, structuredType(s.Type, f.Objects, g.sourceTypes))
			}
			if !ok || (s.Type != "" && structuredType(s.Type, f.Objects, g.sourceTypes) != t) || !g.declare(bindings, b, s.Name, t, v, s.Mutable, s.Binding) {
				return 0, false
			}
		case Assign:
			n, ok := s.Target.(Name)
			if !ok {
				// Extended mode supports checked scalar/string compound updates.
				if s.Op != "=" && !strictGate(knob.CompilerExtendedTyped) {
					return 0, false
				}
				switch target := s.Target.(type) {
				case Field:
					obj, t, ok := g.expr(target.X, bindings, &b, 0)
					ft := f.FieldType(t, target.N)
					if !ok || !ir.ValueType(ft) {
						return 0, false
					}
					v, vt, ok := g.extendedExprAs(s.Value, bindings, &b, 0, ft)
					if !ok || vt != ft {
						return 0, false
					}
					if s.Op != "=" {
						old := g.read(b, ft, ir.FieldRead, target.N, obj)
						v, ok = g.compound(&b, ft, old, v, s.Op, validLiteralShift(s.Value))
						if !ok {
							return 0, false
						}
					}
					if scalarFieldEnabled(knob.CompilerScalarFieldIR) && ir.ScalarType(ft) {
						f.Emit(b, ir.Void, ir.ScalarFieldWrite, target.N, obj, v)
					} else {
						box := g.storage(b, v, vt)
						f.Emit(b, ir.Void, ir.FieldWrite, target.N, obj, box)
					}
				case Index:
					obj, t, ok := g.expr(target.X, bindings, &b, 0)
					elem, keyType := ir.MapElem(t), ir.MapKey(t)
					op := ir.MapWrite
					if elem == "" {
						elem, keyType = ir.ArrayElem(t), ir.Int
						op = ir.ArrayWrite
					}
					if !ok || elem == "" {
						return 0, false
					}
					key, kt, ok := g.extendedExprAs(checkedIndexKey(target), bindings, &b, 0, keyType)
					if !ok || kt != keyType {
						return 0, false
					}
					literal := ""
					kb := key
					if op == ir.ArrayWrite && rawIndexArray(elem) {
						literal = "raw"
					} else {
						kb = g.storage(b, key, kt)
					}
					v, vt, ok := g.extendedExprAs(s.Value, bindings, &b, 0, elem)
					if !ok || vt != elem {
						return 0, false
					}
					if s.Op != "=" {
						read := ir.MapRead
						if op == ir.ArrayWrite {
							read = ir.ArrayRead
						}
						old := g.read(b, elem, read, literal, obj, kb)
						v, ok = g.compound(&b, elem, old, v, s.Op, validLiteralShift(s.Value))
						if !ok {
							return 0, false
						}
					}
					vb := v
					if literal != "raw" {
						vb = g.storage(b, v, vt)
					}
					f.Emit(b, ir.Void, op, literal, obj, kb, vb)
				default:
					return 0, false
				}
				continue
			}
			if s.Op == ":=" {
				v, t, ok := g.expr(s.Value, bindings, &b, 0)
				if !ok || !g.declare(bindings, b, n.S, t, v, true, n.Binding) {
					return 0, false
				}
				continue
			}
			binding, ok := structuredBinding(bindings, n)
			if !ok || !binding.slot {
				return 0, false
			}
			if ir.FixedWidth(binding.typ) > 0 && s.Op != "=" {
				rhs, rt, ok := g.expr(s.Value, bindings, &b, 0)
				if !ok {
					return 0, false
				}
				op := strings.TrimSuffix(s.Op, "=")
				if op == "++" || op == "--" {
					if rt != ir.Int {
						return 0, false
					}
					rhs = f.Emit(b, binding.typ, ir.IntegerCast, "", rhs)
					if op == "++" {
						op = "+"
					} else {
						op = "-"
					}
				}
				old := f.Emit(b, binding.typ, ir.Load, "", binding.id)
				v, _ := g.fixedBinary(&b, binding.typ, op, old, rhs, fixedLiteralShift(s.Value, binding.typ))
				f.Emit(b, ir.Void, ir.Store, "", binding.id, v)
				continue
			}
			v, t, ok := g.exprAs(s.Value, bindings, &b, 0, binding.typ)
			if !ok || t != binding.typ {
				return 0, false
			}
			if ir.ManagedType(t) {
				if s.Op != "=" {
					if !strictGate(knob.CompilerExtendedTyped) || t != ir.String || s.Op != "+=" {
						return 0, false
					}
					old := g.read(b, t, ir.RootLoad, "", binding.id)
					v = g.read(b, t, ir.StringBinary, "+", old, v)
				}
				f.Emit(b, ir.Void, ir.RootStore, "", binding.id, v)
				continue
			}
			if s.Op != "=" {
				old := f.Emit(b, t, ir.Load, "", binding.id)
				v, ok = g.compound(&b, t, old, v, s.Op, validLiteralShift(s.Value))
				if !ok {
					return 0, false
				}
			}
			f.Emit(b, ir.Void, ir.Store, "", binding.id, v)
		case TryCatch:
			if !strictGate(knob.CompilerExtendedTyped) {
				return 0, false
			}
			outer := g.handler
			catch := g.addBlock()
			g.handler = catch
			start := g.addBlock()
			g.branch(b, start)
			a, ok := g.statements(s.Body, copyScalarBindings(bindings), start, depth+1, loop)
			g.handler = outer
			if !ok {
				return 0, false
			}
			local := copyScalarBindings(bindings)
			err := g.read(catch, ir.Any, ir.TakeError, "")
			if !g.declare(local, catch, s.Name, ir.Any, err, false, s.Binding) {
				return 0, false
			}
			c, ok := g.statements(s.Handler, local, catch, depth+1, loop)
			if !ok {
				return 0, false
			}
			// Even a single surviving try/catch path must leave the old
			// protected region before subsequent statements are lowered.
			b = -1
			if a >= 0 || c >= 0 {
				b = g.addBlock()
				if a >= 0 {
					g.branch(a, b)
				}
				if c >= 0 {
					g.branch(c, b)
				}
			}
		case Throw:
			if !strictGate(knob.CompilerExtendedTyped) {
				return 0, false
			}
			v, t, ok := g.expr(s.Value, bindings, &b, 0)
			if !ok {
				return 0, false
			}
			raised := g.read(b, ir.Unit, ir.RaiseError, "", g.storage(b, v, t))
			if g.handler >= 0 {
				g.branch(b, g.handler)
			} else {
				f.Blocks[b].End = ir.Terminator{Kind: "raise", Value: raised}
			}
			b = -1
		case Return:
			if s.X == nil && f.Result() == ir.Unit {
				v := g.read(b, ir.Unit, ir.Null, "")
				f.Blocks[b].End = ir.Terminator{Kind: "ret", Value: v}
				b = -1
				continue
			}
			v, t, ok := g.exprAs(s.X, bindings, &b, 0, f.Result())
			if !ok || t != f.Result() {
				return 0, false
			}
			f.Blocks[b].End = ir.Terminator{Kind: "ret", Value: v}
			b = -1
		case If:
			if strictGate(knob.CompilerExtendedTyped) {
				if lit, yes := s.Cond.(Lit); yes {
					if truth, yes := lit.V.(bool); yes {
						branch := s.Else
						if truth {
							branch = s.Then
						}
						var ok bool
						b, ok = g.statements(branch, copyScalarBindings(bindings), b, depth+1, loop)
						if !ok {
							return 0, false
						}
						continue
					}
				}
			}
			v, t, ok := g.expr(s.Cond, bindings, &b, 0)
			if !ok || t != ir.Bool {
				return 0, false
			}
			yes, no := g.addBlock(), g.addBlock()
			g.cond(b, v, yes, no)
			a, ok := g.statements(s.Then, copyScalarBindings(bindings), yes, depth+1, loop)
			if !ok {
				return 0, false
			}
			c, ok := g.statements(s.Else, copyScalarBindings(bindings), no, depth+1, loop)
			if !ok {
				return 0, false
			}
			if a < 0 {
				b = c
			} else if c < 0 {
				b = a
			} else {
				b = g.addBlock()
				g.branch(a, b)
				g.branch(c, b)
			}
		case While:
			head, run, exit := g.addBlock(), g.addBlock(), g.addBlock()
			g.branch(b, head)
			cond := head
			f.Emit(cond, ir.Void, ir.Poll, structuredLoopPollKind())
			v, t, ok := g.expr(s.Cond, bindings, &cond, 0)
			if !ok || t != ir.Bool {
				return 0, false
			}
			g.cond(cond, v, run, exit)
			tail, ok := g.statements(s.Body, copyScalarBindings(bindings), run, depth+1, &scalarLoop{exit, head})
			if !ok {
				return 0, false
			}
			if tail >= 0 {
				g.branch(tail, head)
			}
			b = exit
		case For:
			local := copyScalarBindings(bindings)
			if s.Init != nil {
				var ok bool
				b, ok = g.statements([]Stmt{s.Init}, local, b, depth+1, loop)
				if !ok || b < 0 {
					return 0, false
				}
			}
			head, run, post, exit := g.addBlock(), g.addBlock(), g.addBlock(), g.addBlock()
			g.branch(b, head)
			cond := head
			f.Emit(cond, ir.Void, ir.Poll, structuredLoopPollKind())
			v, t, ok := g.expr(s.Cond, local, &cond, 0)
			if !ok || t != ir.Bool {
				return 0, false
			}
			g.cond(cond, v, run, exit)
			tail, ok := g.statements(s.Body, copyScalarBindings(local), run, depth+1, &scalarLoop{exit, post})
			if !ok {
				return 0, false
			}
			if tail >= 0 {
				g.branch(tail, post)
			}
			tail = post
			if s.Post != nil {
				tail, ok = g.statements([]Stmt{s.Post}, local, post, depth+1, loop)
				if !ok || tail < 0 {
					return 0, false
				}
			}
			g.branch(tail, head)
			b = exit
		case Flow:
			if loop == nil {
				return 0, false
			}
			if s.Kind == "break" {
				g.branch(b, loop.exit)
			} else if s.Kind == "continue" {
				g.branch(b, loop.next)
			} else {
				return 0, false
			}
			b = -1
		case ExprStmt:
			if _, _, ok := g.expr(s.X, bindings, &b, 0); !ok {
				return 0, false
			}
		default:
			return 0, false
		}
	}
	return b, true
}

func structuredObjectLimit() int {
	if strictGate(knob.CompilerExtendedTyped) {
		return 256
	}
	return 64
}

func structuredStatementDepth() int {
	if strictGate(knob.CompilerExtendedTyped) {
		return 256
	}
	return 32
}
func structuredBlockLimit() int {
	if strictGate(knob.CompilerExtendedTyped) {
		return 2048
	}
	return 256
}
func structuredLoopPollKind() string {
	if strictGate(knob.CompilerExtendedTyped) {
		return "loop"
	}
	return ""
}
func structuredBodyLimit() int {
	if strictGate(knob.CompilerExtendedTyped) {
		return 1024
	}
	return 16
}

func structuredFunction(fn FnDecl, signatures map[string]ir.Signature, scalarReplace bool, objects map[ir.Type]ir.ObjectSchema, pool *sourceTypePool, fuse bool) (*ir.Function, bool) {
	sig, ok := signatures[fn.Name]
	if !ok || len(fn.Body) > structuredBodyLimit() || (len(fn.Body) == 0 && sig.Result() != ir.Unit) {
		return nil, false
	}
	f := ir.NewWithSignature(fn.Name, sig)
	f.Signatures = signatures
	f.Objects = objects
	g := structuredBuilder{f: f, signatures: signatures, handler: -1, sourceTypes: pool, fuse: fuse}
	names := map[string]scalarBinding{}
	for i, p := range fn.Params {
		names[p.Name] = scalarBinding{ir.ValueID(i), sig.Param(i), false}
		if key := symbolKey(p.Binding); key != "" {
			names[key] = names[p.Name]
		}
		if ir.ManagedType(sig.Param(i)) {
			f.Emit(0, ir.Void, ir.Root, "", ir.ValueID(i))
		}
	}
	tail, ok := g.statements(fn.Body, names, 0, 0, nil)
	if !ok {
		return nil, false
	}
	if tail >= 0 && f.Result() == ir.Unit {
		v := g.read(tail, ir.Unit, ir.Null, "")
		f.Blocks[tail].End = ir.Terminator{Kind: "ret", Value: v}
		tail = -1
	}
	if tail >= 0 {
		return nil, false
	}
	if !g.splitExceptionEdges() {
		return nil, false
	}
	// Remove only graph-unreachable generated blocks, then verify again.
	// The pruning pass itself verifies its complete remapped graph.
	if err := f.VerifyFast(); err != nil && !(strictGate(knob.CompilerExtendedTyped) && strings.HasSuffix(err.Error(), ": unreachable block") && f.PruneUnreachable()) {
		if knob.CompilerTypedCoverage.Get() == "1" {
			fmt.Fprintln(os.Stderr, "TJ typed verifier function="+fn.Name+":", err)
		}
		return nil, false
	}
	if scalarReplace && !f.ExtendedGraph() {
		return f.FoldPrivateArrays(), true
	}
	return f, true
}

// Lower a checked, exact-owner class method for private-object interpretation
// only. A void initializer receives a synthetic scalar result; it is never
// emitted as a native function or entered in the public signature registry.
func structuredPrivateMethod(class string, m ClassMethod, signatures map[string]ir.Signature, objects map[ir.Type]ir.ObjectSchema, pool *sourceTypePool, fuse bool) (*ir.Function, bool) {
	fn := m.Fn
	receiver := ir.ObjectType(class)
	schema, ok := objects[receiver]
	if !ok || schema.Constructible || m.Static || len(fn.Params) < 1 || len(fn.Body) == 0 || len(fn.Body) > 16 || fn.Params[0].Name != "self" {
		return nil, false
	}
	init := fn.Name == "init"
	method := schema.Methods[fn.Name]
	if init {
		method = schema.Init
	}
	if method.Symbol != class+"_"+fn.Name || method.ParamCount() != len(fn.Params)-1 {
		return nil, false
	}
	result := method.Result()
	if init {
		if result != ir.Void || !schema.ClassConstructible {
			return nil, false
		}
		result = ir.Int
	} else if !ir.ScalarType(result) {
		return nil, false
	}
	params := append([]ir.Type{receiver}, method.Params()...)
	f := ir.New(string(receiver)+"#"+fn.Name, params, result)
	f.Signatures = signatures
	f.Objects = objects
	g := structuredBuilder{f: f, signatures: signatures, handler: -1, sourceTypes: pool, fuse: fuse}
	bindings := map[string]scalarBinding{}
	for i, p := range fn.Params {
		bindings[p.Name] = scalarBinding{ir.ValueID(i), params[i], false}
		if key := symbolKey(p.Binding); key != "" {
			bindings[key] = bindings[p.Name]
		}
		if ir.ManagedType(params[i]) {
			f.Emit(0, ir.Void, ir.Root, "", ir.ValueID(i))
		}
	}
	if init {
		for _, st := range fn.Body {
			if a, ok := st.(Assign); !ok || a.Op != "=" {
				return nil, false
			}
		}
	}
	tail, ok := g.statements(fn.Body, bindings, 0, 0, nil)
	if !ok {
		return nil, false
	}
	if init {
		if tail != 0 {
			return nil, false
		}
		zero := f.Emit(0, ir.Int, ir.Const, "0")
		f.Blocks[0].End = ir.Terminator{Kind: "ret", Value: zero}
	} else if tail >= 0 {
		return nil, false
	}
	if len(g.handlers) > 0 {
		return nil, false
	}
	if e := f.VerifyFast(); e != nil {
		return nil, false
	}
	return f, true
}

// Native method lowering uses its actual ABI, not the private optimizer's
// synthetic integer result for initializers.
func structuredNativeMethod(owner string, m ClassMethod, signatures map[string]ir.Signature, objects map[ir.Type]ir.ObjectSchema, pool *sourceTypePool, fuse bool) (*ir.Function, bool) {
	fn := m.Fn
	params := make([]ir.Type, len(fn.Params))
	for i, p := range fn.Params {
		typ := p.Type
		if i == 0 && p.Name == "self" && !m.Static {
			typ = owner
		}
		params[i] = structuredType(typ, objects, pool)
		if !ir.ValueType(params[i]) {
			return nil, false
		}
	}
	result := structuredType(fn.Ret, objects, pool)
	if !ir.ValueType(result) {
		return nil, false
	}
	fn.Name = owner + "_" + fn.Name
	// Avoid mutating the published module signature registry.
	local := make(map[string]ir.Signature, len(signatures)+1)
	for k, v := range signatures {
		local[k] = v
	}
	if _, exists := local[fn.Name]; exists {
		return nil, false
	}
	local[fn.Name] = ir.NewSignature(params, result)
	return structuredFunction(fn, local, false, objects, pool, fuse)
}

func (g *structuredBuilder) addBlock() int {
	b := g.f.AddBlock()
	if g.handler >= 0 {
		if g.handlers == nil {
			g.handlers = map[int]int{}
		}
		g.handlers[b] = g.handler
	}
	return b
}

// Any potentially throwing runtime operation receives a local exceptional
// successor before lowering. Values remain rooted across the check; phi edges
// refer to the final continuation of the original predecessor.
func typedMayThrow(op ir.Op) bool {
	switch op {
	case ir.Call, ir.MethodCall, ir.ClassInit, ir.RuntimeCall, ir.RawPacked, ir.StringBinary, ir.DynamicEq, ir.TaskSpawn, ir.ArrayRead, ir.MapRead, ir.ArrayWrite, ir.MapWrite, ir.FieldRead, ir.FieldWrite, ir.ScalarFieldWrite, ir.ScalarObjectNew, ir.ObjectNew, ir.ClassNew, ir.ArrayNew, ir.MapNew, ir.Div, ir.Rem, ir.RaiseError, ir.TypeCast:
		return true
	}
	return false
}
func (g *structuredBuilder) splitExceptionEdges() bool {
	if len(g.handlers) == 0 {
		return true
	}
	f := g.f
	n := len(f.Blocks)
	last := make([]int, n)
	for b := 0; b < n; b++ {
		last[b] = b
		handler, ok := g.handlers[b]
		if !ok {
			continue
		}
		old := f.Blocks[b]
		f.Blocks[b] = ir.Block{}
		cur := b
		for i := 0; i < len(old.Instructions); i++ {
			in := old.Instructions[i]
			f.Blocks[cur].Instructions = append(f.Blocks[cur].Instructions, in)
			if !typedMayThrow(in.Op) {
				continue
			}
			if i+1 < len(old.Instructions) && old.Instructions[i+1].Op == ir.Root && old.Instructions[i+1].Args[0] == in.ID {
				i++
				f.Blocks[cur].Instructions = append(f.Blocks[cur].Instructions, old.Instructions[i])
			}
			check := f.Emit(cur, ir.Bool, ir.ErrorPending, "")
			if in.Op == ir.RaiseError {
				continue
			} // always branches to the active handler
			cont := f.AddBlock()
			if len(f.Blocks) > structuredBlockLimit() {
				return false
			}
			g.cond(cur, check, handler, cont)
			cur = cont
		}
		f.Blocks[cur].End = old.End
		last[b] = cur
	}
	for b := range f.Blocks {
		for i := range f.Blocks[b].Instructions {
			in := &f.Blocks[b].Instructions[i]
			if in.Op == ir.Phi {
				for j, p := range in.Incoming {
					in.Incoming[j] = last[p]
				}
			}
		}
	}
	return true
}

// Dispatch is a verified typed CFG. Every arm tests the exact runtime class
// before narrowing the receiver; all arguments and results remain rooted.
func structuredInterface(gen *llvmGen, cl ClassDecl, m ClassMethod, sigs map[string]ir.Signature, objects map[ir.Type]ir.ObjectSchema, pool *sourceTypePool) (*ir.Function, bool) {
	typ := ir.ObjectType(cl.Name)
	sig, ok := objects[typ].Methods[m.Fn.Name]
	if !ok || !ir.ValueType(sig.Result()) {
		return nil, false
	}
	params := append([]ir.Type{typ}, sig.Params()...)
	f := ir.New(sig.Symbol, params, sig.Result())
	f.Objects = objects
	f.Signatures = sigs
	g := structuredBuilder{f: f, signatures: sigs, handler: -1, sourceTypes: pool}
	for i, t := range params {
		if ir.ManagedType(t) {
			f.Emit(0, ir.Void, ir.Root, "", ir.ValueID(i))
		}
	}
	names := []string{}
	for name := range gen.classes {
		if concreteDispatchTarget(gen.classes, name, cl.Name, cl.Flavor == "interface") {
			names = append(names, name)
		}
	}
	sortStrings(names)
	b := 0
	for _, name := range names {
		ct := ir.ObjectType(name)
		method, ok := objects[ct].Methods[m.Fn.Name]
		if !ok || method.Result() != sig.Result() {
			return nil, false
		}
		literal := g.read(b, ir.String, ir.StringNew, name)
		match := g.read(b, ir.BoxType(ir.Bool), ir.RuntimeCall, "isType", 0, literal)
		cond := f.Emit(b, ir.Bool, ir.Unbox, "", match)
		yes, no := g.addBlock(), g.addBlock()
		g.cond(b, cond, yes, no)
		obj := g.read(yes, ct, ir.TypeCast, "", 0, literal)
		args := []ir.ValueID{obj}
		for i := 1; i < len(params); i++ {
			args = append(args, ir.ValueID(i))
		}
		target := m.Fn.Name
		if _, exists := objects[ct].Methods[directMethodPrefix+target]; exists {
			target = directMethodPrefix + target
		}
		v := g.read(yes, sig.Result(), ir.MethodCall, target, args...)
		f.Blocks[yes].End = ir.Terminator{Kind: "ret", Value: v}
		b = no
	}
	msg := g.read(b, ir.String, ir.StringNew, "invalid receiver for "+cl.Flavor+" "+cl.Name+"."+m.Fn.Name)
	err := g.read(b, ir.Unit, ir.RaiseError, "", msg)
	f.Blocks[b].End = ir.Terminator{Kind: "raise", Value: err}
	if !g.splitExceptionEdges() {
		return nil, false
	}
	if e := f.VerifyFast(); e != nil {
		if knob.CompilerTypedCoverage.Get() == "1" {
			fmt.Fprintln(os.Stderr, e)
		}
		return nil, false
	}
	return f, true
}
