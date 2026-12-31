package tj

import "tjlang/internal/tj/ir"

const shiftErrorCode = "ShiftOutOfRange"
const shiftErrorMessage = "shift count must be between 0 and 63"

func validLiteralShift(e Expr) bool {
	if lit, ok := e.(Lit); ok {
		n, ok := lit.V.(int64)
		return ok && n >= 0 && n < 64
	}
	return false
}

// The raw shift instructions have masked-count semantics. Source operations
// additionally require the original count to be in [0,63]. The invalid edge
// raises an ordinary Error, so existing try/finally and propagation machinery
// handles it without any C arithmetic or allocation on the valid edge.
func (g *structuredBuilder) bitwise(block *int, operator string, a, b ir.ValueID, literalShift bool) ir.ValueID {
	f := g.f
	op := map[string]ir.Op{"&": ir.BitAnd, "|": ir.BitOr, "^": ir.BitXor, "<<": ir.Shl, ">>": ir.AShr}[operator]
	if (op == ir.Shl || op == ir.AShr) && !literalShift {
		mask := f.Emit(*block, ir.Int, ir.Const, "63")
		masked := f.Emit(*block, ir.Int, ir.BitAnd, "", b, mask)
		valid := f.Emit(*block, ir.Bool, ir.Eq, "", b, masked)
		good, invalid := g.addBlock(), g.addBlock()
		g.cond(*block, valid, good, invalid)
		code := g.read(invalid, ir.String, ir.StringNew, shiftErrorCode)
		message := g.read(invalid, ir.String, ir.StringNew, shiftErrorMessage)
		g.read(invalid, ir.Unit, ir.RuntimeCall, "raiseError", code, message)
		// raiseError always sets the error state; exception-edge insertion
		// handles the local catch, or propagation at module finalization.
		g.branch(invalid, good)
		*block = good
	}
	return f.Emit(*block, ir.Int, op, "", a, b)
}

// Keep the Go reference native emitter safe as well. It is not used by the
// strict retained backend, whose typed graph models the exceptional edge.
func (g *llvmGen) legacyShiftCount(count string, literal bool) string {
	if literal {
		return count
	}
	mask := g.tmp()
	g.emit(mask + " = and i64 " + count + ", 63")
	valid := g.tmp()
	g.emit(valid + " = icmp eq i64 " + count + ", " + mask)
	suffix := valid[2:]
	good, bad := "shift.valid."+suffix, "shift.invalid."+suffix
	g.emit("br i1 " + valid + ", label %" + good + ", label %" + bad)
	g.terminated = true
	g.label(bad)
	code := g.call("tj_string", "ptr "+g.cstr(shiftErrorCode))
	message := g.call("tj_string", "ptr "+g.cstr(shiftErrorMessage))
	g.call("tj_raise_library_error", "ptr "+code, "ptr "+message)
	g.branch(good)
	g.label(good)
	return mask
}
