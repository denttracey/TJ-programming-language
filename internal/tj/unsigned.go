package tj

import (
	"strconv"
	"tjlang/internal/tj/ir"
)

func fixedSource(t string) bool   { return ir.FixedType(t) != "" }
func integerSource(t string) bool { return t == "int" || t == "int64" || fixedSource(t) }
func fixedResult(op, a, b string) (string, bool) {
	if !fixedSource(a) {
		return "", false
	}
	if op == "<<" || op == ">>" {
		return a, b == "int" || b == "int64"
	}
	if a != b || !ir.FixedOperator(op) {
		return "", false
	}
	if ir.FixedCompare(op) {
		return "bool", true
	}
	return a, true
}

func (g *structuredBuilder) fixedGuard(block *int, valid ir.ValueID, code, message string) {
	good, bad := g.addBlock(), g.addBlock()
	g.cond(*block, valid, good, bad)
	c := g.read(bad, ir.String, ir.StringNew, code)
	m := g.read(bad, ir.String, ir.StringNew, message)
	g.read(bad, ir.Unit, ir.RuntimeCall, "raiseError", c, m)
	g.branch(bad, good)
	*block = good
}
func (g *structuredBuilder) fixedBinary(block *int, t ir.Type, op string, a, b ir.ValueID, literalShift bool) (ir.ValueID, ir.Type) {
	f := g.f
	if op == "<<" || op == ">>" {
		if !literalShift {
			mask := f.Emit(*block, ir.Int, ir.Const, strconv.Itoa(ir.FixedWidth(t)-1))
			masked := f.Emit(*block, ir.Int, ir.BitAnd, "", b, mask)
			valid := f.Emit(*block, ir.Bool, ir.Eq, "", b, masked)
			g.fixedGuard(block, valid, shiftErrorCode, "shift count must be between 0 and "+strconv.Itoa(ir.FixedWidth(t)-1))
		}
		b = f.Emit(*block, t, ir.IntegerCast, "", b)
	}
	if op == "/" || op == "%" {
		zero := f.Emit(*block, t, ir.Const, "0")
		valid := f.Emit(*block, ir.Bool, ir.FixedBinary, "!=", b, zero)
		g.fixedGuard(block, valid, "DivisionByZero", "division by zero")
	}
	result := t
	if ir.FixedCompare(op) {
		result = ir.Bool
	}
	return f.Emit(*block, result, ir.FixedBinary, op, a, b), result
}
func fixedLiteralShift(e Expr, t ir.Type) bool {
	if l, ok := e.(Lit); ok {
		n, ok := l.V.(int64)
		return ok && n >= 0 && n < int64(ir.FixedWidth(t))
	}
	return false
}
