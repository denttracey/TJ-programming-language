package tj

import (
	"fmt"
	"strconv"
	"tjlang/internal/tj/ir"
)

func fixedVMTag(t string) ValueTag {
	switch t {
	case "int8":
		return ValueSInt8
	case "int16":
		return ValueSInt16
	case "int32":
		return ValueSInt32
	case "uint8":
		return ValueUInt8
	case "uint16":
		return ValueUInt16
	case "uint32":
		return ValueUInt32
	case "uint64":
		return ValueUInt64
	}
	return ValueNull
}
func fixedVMWidth(t ValueTag) int {
	switch t {
	case ValueUInt8, ValueSInt8:
		return 8
	case ValueUInt16, ValueSInt16:
		return 16
	case ValueUInt32, ValueSInt32:
		return 32
	case ValueUInt64:
		return 64
	}
	return 0
}
func fixedVMSigned(t ValueTag) bool { return t == ValueSInt8 || t == ValueSInt16 || t == ValueSInt32 }

func fixedVMValue(t ValueTag, n uint64) TJValue {
	width := fixedVMWidth(t)
	if width < 64 {
		n &= (uint64(1) << width) - 1
	}
	if fixedVMSigned(t) {
		return TJValue{Tag: t, I: int64(n<<(64-width)) >> (64 - width)}
	}
	return TJValue{Tag: t, I: int64(n)}
}
func fixedVMString(v TJValue) string {
	if fixedVMSigned(v.Tag) {
		return strconv.FormatInt(v.I, 10)
	}
	return strconv.FormatUint(uint64(v.I), 10)
}
func applyFixedVM(op string, a, b TJValue, m *TJMemory) (TJValue, error) {
	width := fixedVMWidth(a.Tag)
	if width == 0 {
		return NullValue(), fmt.Errorf("fixed-width integer left operand required")
	}
	x, y := uint64(a.I), uint64(b.I)
	wrap := func(n uint64) (TJValue, error) { return fixedVMValue(a.Tag, n), nil }
	if op == "<<" || op == ">>" {
		if b.Tag != ValueInt || b.I < 0 || b.I >= int64(width) {
			return vmRuntimeError(m, shiftErrorCode, "shift count must be between 0 and "+strconv.Itoa(width-1))
		}
		if op == "<<" {
			return wrap(x << y)
		}
		if fixedVMSigned(a.Tag) {
			return wrap(uint64(a.I >> y))
		}
		return wrap(x >> y)
	}
	// ++ and -- are parser-generated +/- 1; source checker has already
	// rejected ordinary mixed arithmetic.
	if a.Tag != b.Tag {
		if b.Tag != ValueInt || b.I != 1 || (op != "+" && op != "-") {
			return NullValue(), fmt.Errorf("fixed-width integer operand mismatch")
		}
	}
	switch op {
	case "+":
		return wrap(x + y)
	case "-":
		return wrap(x - y)
	case "*":
		return wrap(x * y)
	case "/", "%":
		if y == 0 {
			return vmRuntimeError(m, "DivisionByZero", "division by zero")
		}
		if fixedVMSigned(a.Tag) {
			if op == "/" {
				return wrap(uint64(a.I / b.I))
			}
			return wrap(uint64(a.I % b.I))
		}
		if op == "/" {
			return wrap(x / y)
		}
		return wrap(x % y)
	case "&":
		return wrap(x & y)
	case "|":
		return wrap(x | y)
	case "^":
		return wrap(x ^ y)
	case "==":
		return BoolValue(x == y), nil
	case "!=":
		return BoolValue(x != y), nil
	case "<":
		if fixedVMSigned(a.Tag) {
			return BoolValue(a.I < b.I), nil
		}
		return BoolValue(x < y), nil
	case "<=":
		if fixedVMSigned(a.Tag) {
			return BoolValue(a.I <= b.I), nil
		}
		return BoolValue(x <= y), nil
	case ">":
		if fixedVMSigned(a.Tag) {
			return BoolValue(a.I > b.I), nil
		}
		return BoolValue(x > y), nil
	case ">=":
		if fixedVMSigned(a.Tag) {
			return BoolValue(a.I >= b.I), nil
		}
		return BoolValue(x >= y), nil
	}
	return NullValue(), fmt.Errorf("unsupported fixed-width integer operator %s", op)
}
func fixedVMConvert(name string, args []TJValue, p Pos) (TJValue, error) {
	if len(args) != 1 || (args[0].Tag != ValueInt && fixedVMWidth(args[0].Tag) == 0) {
		return NullValue(), diag(p, "integer conversion requires one integer")
	}
	if ir.FixedType(name) == "" {
		return IntValue(args[0].I), nil
	}
	return fixedVMValue(fixedVMTag(name), uint64(args[0].I)), nil
}
