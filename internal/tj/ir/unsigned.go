package ir

import "strconv"

// Logical unsigned types retain signedness even at the shared i64 LLVM ABI.
const (
	UInt8  Type = "i8"
	UInt16 Type = "i16"
	UInt32 Type = "i32"
	UInt64 Type = "u64"
	SInt8  Type = "s8"
	SInt16 Type = "s16"
	SInt32 Type = "s32"
)

func FixedWidth(t Type) int {
	switch t {
	case UInt8, SInt8:
		return 8
	case UInt16, SInt16:
		return 16
	case UInt32, SInt32:
		return 32
	case UInt64:
		return 64
	}
	return 0
}
func SignedFixed(t Type) bool { return t == SInt8 || t == SInt16 || t == SInt32 }

func IntegerWidth(t Type) int {
	if t == Int {
		return 64
	}
	return FixedWidth(t)
}
func FixedType(name string) Type {
	switch name {
	case "int8":
		return SInt8
	case "int16":
		return SInt16
	case "int32":
		return SInt32
	case "uint8":
		return UInt8
	case "uint16":
		return UInt16
	case "uint32":
		return UInt32
	case "uint64":
		return UInt64
	}
	return ""
}
func FixedCompare(op string) bool {
	switch op {
	case "==", "!=", "<", "<=", ">", ">=":
		return true
	}
	return false
}
func FixedOperator(op string) bool {
	if FixedCompare(op) {
		return true
	}
	switch op {
	case "+", "-", "*", "/", "%", "&", "|", "^", "<<", ">>":
		return true
	}
	return false
}
func validFixedConst(t Type, s string) bool {
	if SignedFixed(t) {
		n, err := strconv.ParseInt(s, 10, FixedWidth(t))
		return err == nil && strconv.FormatInt(n, 10) == s
	}
	n, err := strconv.ParseUint(s, 10, FixedWidth(t))
	return err == nil && strconv.FormatUint(n, 10) == s
}
func (b *TargetBody) integerCast(name string, from, to Type, value string) {
	a, z := IntegerWidth(from), IntegerWidth(to)
	if a == z {
		b.Emit(canonicalBinary, name, "add", string(LLVMType(to)), value, "0")
		return
	}
	op := "zext"
	if SignedFixed(from) {
		op = "sext"
	}
	if a > z {
		op = "trunc"
	}
	b.Emit(canonicalCast, name, op, string(LLVMType(from)), value, string(LLVMType(to)))
}
func (b *TargetBody) fixedBinary(name string, t Type, op, a, c string) {
	typ := string(LLVMType(t))
	instr := map[string]string{"+": "add", "-": "sub", "*": "mul", "/": "udiv", "%": "urem", "&": "and", "|": "or", "^": "xor", "<<": "shl", ">>": "lshr", "==": "icmp eq", "!=": "icmp ne", "<": "icmp ult", "<=": "icmp ule", ">": "icmp ugt", ">=": "icmp uge"}[op]
	if SignedFixed(t) {
		switch op {
		case "/":
			instr = "sdiv"
		case "%":
			instr = "srem"
		case ">>":
			instr = "ashr"
		case "<":
			instr = "icmp slt"
		case "<=":
			instr = "icmp sle"
		case ">":
			instr = "icmp sgt"
		case ">=":
			instr = "icmp sge"
		}
	}
	if op == "<<" || op == ">>" {
		masked := name + ".shift.count"
		b.Emit(canonicalBinary, masked, "and", typ, c, strconv.Itoa(FixedWidth(t)-1))
		c = masked
	}
	if op == "/" || op == "%" {
		nonzero := name + ".nonzero"
		safe := name + ".divisor"
		b.Emit(canonicalBinary, nonzero, "icmp ne", typ, c, "0")
		if SignedFixed(t) {
			// MIN/-1 must wrap, not create LLVM poison. Divide MIN by 1
			// on that exceptional arithmetic pair: quotient MIN, remainder 0.
			isMin, isMinusOne, overflow, noOverflow, valid := name+".min", name+".minusone", name+".overflow", name+".nooverflow", name+".valid"
			b.Emit(canonicalBinary, isMin, "icmp eq", typ, a, strconv.FormatInt(-(int64(1)<<(FixedWidth(t)-1)), 10))
			b.Emit(canonicalBinary, isMinusOne, "icmp eq", typ, c, "-1")
			b.Emit(canonicalBinary, overflow, "and", "i1", isMin, isMinusOne)
			b.Emit(canonicalBinary, noOverflow, "xor", "i1", overflow, "true")
			b.Emit(canonicalBinary, valid, "and", "i1", nonzero, noOverflow)
			nonzero = valid
		}
		b.Emit(canonicalSelect, safe, nonzero, typ, c, "1")
		c = safe
	}
	b.Emit(canonicalBinary, name, instr, typ, a, c)
}
