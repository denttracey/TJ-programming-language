package ir

import "strings"

type RuntimeSignature struct {
	Symbol, Result string
	Params         []string
}

func RuntimeSpec(name string) (RuntimeSignature, bool) {
	s, ok := runtimeSignatures[name]
	return s, ok
}
func RuntimeVariadic(name string) bool {
	return name == "print" || name == "println" || name == "printError"
}
func RuntimeType(t string) Type {
	switch t {
	case "int", "int64":
		return Int
	case "float", "float64":
		return Float
	case "bool":
		return Bool
	case "string":
		return String
	case "bytes":
		return Bytes
	case "bytearray":
		return ByteArray
	case "any":
		return Any
	case "void":
		return Unit
	case "Task":
		return Task
	case "Error":
		return ErrorValue
	}
	if strings.HasPrefix(t, "[]") {
		return ArrayType(RuntimeType(t[2:]))
	}
	if strings.HasPrefix(t, "map[") {
		k, v, ok := strings.Cut(t[4:], "]")
		if ok {
			return TypedMap(RuntimeType(k), RuntimeType(v))
		}
	}
	return ""
}
func runtimeArgOK(want string, t Type) bool {
	if !ManagedType(t) {
		return false
	}
	switch want {
	case "any":
		return true
	case "binary", "bytes|bytearray":
		return t == Bytes || t == ByteArray
	case "any|bytes", "any|bytearray":
		return true
	case "sequence":
		return t == String || t == Bytes || t == ByteArray || ArrayElem(t) != ""
	case "array":
		return ArrayElem(t) != ""
	case "concrete-type-literal":
		return t == String
	case "int?":
		return t == BoxType(Int)
	}
	return t == StorageType(RuntimeType(want))
}

// The verifier checks a closed manifest symbol, arity, and every boxed
// argument. Unknown symbols can never reach the final serializer.
// RuntimeResult derives polymorphic result types from verified storage operands.
// No dynamic return type is inferred from a mangled name or rendered LLVM.
func RuntimeResult(name string, args []Type) Type {
	if len(args) > 0 {
		switch name {
		case "mapGet":
			return MapElem(args[0])
		case "mapKeys":
			return ArrayType(MapKey(args[0]))
		case "iterationSequence":
			t := args[0]
			if k := MapKey(t); k != "" {
				return ArrayType(k)
			}
			if t == String {
				return ArrayType(String)
			}
			if ArrayElem(t) != "" || t == Bytes || t == ByteArray {
				return t
			}
			return ""
		}
	}
	s, ok := RuntimeSpec(name)
	if !ok {
		return ""
	}
	return RuntimeType(s.Result)
}
func RuntimeOperandType(name string, args []Type, index int) Type {
	if index > 0 && len(args) > 0 {
		if (name == "mapGet" || name == "mapHas") && index == 1 {
			return MapKey(args[0])
		}
		if name == "mapGet" && index == 2 {
			return MapElem(args[0])
		}
		if name == "push" && index == 1 {
			return ArrayElem(args[0])
		}
	}
	s, ok := RuntimeSpec(name)
	if !ok || index >= len(s.Params) || RuntimeVariadic(name) {
		return ""
	}
	t := RuntimeType(s.Params[index])
	if t == Any {
		return ""
	}
	return t
}
func VerifyRuntimeCall(name string, result Type, args []Type) bool {
	s, ok := RuntimeSpec(name)
	if !ok || result != StorageType(RuntimeResult(name, args)) || result == "" {
		return false
	}
	if RuntimeVariadic(name) {
		if len(args) > 256 {
			return false
		}
		for _, t := range args {
			if !ManagedType(t) {
				return false
			}
		}
		return true
	}
	if len(args) != len(s.Params) {
		return false
	}
	switch name {
	case "push":
		return len(args) == 2 && ArrayElem(args[0]) != "" && StorageType(ArrayElem(args[0])) == args[1]
	case "mapGet", "mapHas":
		if len(args) < 2 || MapElem(args[0]) == "" || StorageType(MapKey(args[0])) != args[1] {
			return false
		}
		return name == "mapHas" || (len(args) == 3 && StorageType(MapElem(args[0])) == args[2])
	case "mapKeys":
		return len(args) == 1 && MapKey(args[0]) != ""
	case "iterationSequence":
		return len(args) == 1 && RuntimeResult(name, args) != ""
	}
	for i, t := range args {
		if !runtimeArgOK(s.Params[i], t) {
			return false
		}
	}
	return true
}

// Runtime calls and dynamic aliases are valid verified instructions, but
// cannot be interpreted as pure scalar/private aggregate templates yet.
func (f *Function) ExtendedGraph() bool {
	for _, b := range f.Blocks {
		for _, in := range b.Instructions {
			if in.Op == Null && in.Type() != NullBox && in.Type() != Unit {
				return true
			}
			switch in.Op {
			case RuntimeCall, Unbox, Widen, RawPacked, StringBinary, DynamicEq, TaskSpawn, ErrorPending, TakeError, RaiseError, TypeCast:
				return true
			}
		}
	}
	return false
}

func RawPackedSpec(name string) (string, Type) {
	switch name {
	case "arrayPushRaw_int":
		return "tj_array_push_int_raw", Unit
	case "arrayPushRaw_float":
		return "tj_array_push_float_raw", Unit
	case "arrayPushRaw_bool":
		return "tj_array_push_bool_raw", Unit
	case "monotonicMillis":
		return "tj_monotonic_millis_raw", Int
	case "compilerPackedCFG":
		return "tj_compiler_packed_cfg_raw", Int
	case "compilerPackedDefAt":
		return "tj_compiler_packed_def_at_raw", Int
	case "compilerPackedIndexBlock":
		return "tj_compiler_packed_index_block_raw", Int
	case "compilerPackedRemap":
		return "tj_compiler_packed_remap_raw", Int
	case "compilerPackedSpanGet":
		return "tj_compiler_packed_span_get_raw", Int
	case "compilerPackedValidateRows":
		return "tj_compiler_packed_validate_rows_raw", Int
	case "compilerPackedFill":
		return "tj_compiler_packed_fill_raw", Int
	case "compilerPackedAppendRow":
		return "tj_compiler_packed_append_row_raw", Int
	case "compilerPackedCopy":
		return "tj_compiler_packed_copy_raw", Int
	case "compilerPackedRowField":
		return "tj_compiler_packed_row_field_raw", Int
	case "compilerPackedOperand":
		return "tj_compiler_packed_operand_raw", Int
	case "compilerFormatSpan":
		return "tj_compiler_format_span_raw", String
	case "compilerIRFormat":
		return "tj_compiler_ir_format_raw", BoxType(Bool)
	case "compilerStringByteLen":
		return "tj_compiler_string_byte_len_raw", Int
	case "compilerStringByteAt":
		return "tj_compiler_string_byte_at_raw", Int
	case "compilerPackedGet":
		return "tj_compiler_packed_get_raw_i64", Int
	case "compilerPackedLen":
		return "tj_compiler_packed_len_i64", Int
	case "compilerPackedPush":
		return "tj_compiler_packed_push_raw", BoxType(Bool)
	case "compilerPackedSet":
		return "tj_compiler_packed_set_raw", BoxType(Bool)
	}
	return "", ""
}
func VerifyRawPacked(name string, result Type, args []Type) bool {
	if strings.HasPrefix(name, "arrayPushRaw_") {
		return len(args) == 2 && result == Unit && ScalarType(args[1]) && ArrayElem(args[0]) == args[1] && name == "arrayPushRaw_"+Accessor(args[1])
	}
	if name == "monotonicMillis" {
		return result == Int && len(args) == 0
	}
	target, typ := RawPackedSpec(name)
	sig, ok := RuntimeSpec(name)
	if target == "" || !ok || result != typ || len(args) != len(sig.Params) || len(args) == 0 || !ManagedType(args[0]) {
		return false
	}
	if name == "compilerFormatSpan" || name == "compilerIRFormat" {
		return ArrayElem(args[0]) == String && args[1] == Int && args[2] == Int && args[3] == String && args[4] == String
	}
	for i, t := range args[1:] {
		if sig.Params[i+1] == "any" {
			if !ManagedType(t) {
				return false
			}
			continue
		}
		if t != Int {
			return false
		}
	}
	return true
}
func StringBinaryType(op string) Type {
	switch op {
	case "+":
		return String
	case "==", "!=", "<", "<=", ">", ">=":
		return BoxType(Bool)
	}
	return ""
}

// BinaryOpcode is the stable native binary operator ABI.
func BinaryOpcode(op string) int {
	switch op {
	case "==":
		return 1
	case "!=":
		return 2
	case "+":
		return 3
	case "<":
		return 4
	case "<=":
		return 5
	case ">":
		return 6
	case ">=":
		return 7
	case "-":
		return 8
	case "*":
		return 9
	case "/":
		return 10
	case "%":
		return 11
	}
	return 0
}
