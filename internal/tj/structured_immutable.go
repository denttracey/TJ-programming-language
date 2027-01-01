package tj

import "tjlang/internal/tj/ir"

// Only local typed leaves (and string literals) may cross the eliminated
// intermediate concatenation. Calls, indexing and fields retain their timing.
func immutableLeaf(e Expr, bindings map[string]scalarBinding, t ir.Type) bool {
	switch x := e.(type) {
	case Name:
		b, ok := structuredBinding(bindings, x)
		return ok && b.typ == t
	case Lit:
		_, ok := x.V.(string)
		return ok && t == ir.String
	}
	return false
}

func sliceOperands(e Expr, bindings map[string]scalarBinding, signatures map[string]ir.Signature) []Expr {
	call, ok := e.(Call)
	if !ok {
		return nil
	}
	switch callee := call.F.(type) {
	case Name:
		if _, user := signatures[callee.S]; !user && callee.S == "bytesSlice" && len(call.Args) == 3 {
			return call.Args
		}
	case Field:
		if callee.N == "slice" && len(call.Args) == 2 && immutableLeaf(callee.X, bindings, ir.Bytes) {
			return []Expr{callee.X, call.Args[0], call.Args[1]}
		}
	}
	return nil
}

func (g *structuredBuilder) concat3(es []Expr, bindings map[string]scalarBinding, block *int, depth int, t ir.Type, name string) (ir.ValueID, ir.Type, bool) {
	args := make([]ir.ValueID, 0, 3)
	for _, e := range es {
		v, typ, ok := g.exprAs(e, bindings, block, depth+1, t)
		if !ok || typ != t {
			return 0, "", false
		}
		args = append(args, v)
	}
	return g.read(*block, t, ir.RawPacked, name, args...), t, true
}
