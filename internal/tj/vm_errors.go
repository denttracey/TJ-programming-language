package tj

import (
	"errors"
	"strconv"
)

func vmRuntimeError(memory *TJMemory, code, message string) (TJValue, error) {
	if memory == nil {
		return NullValue(), errors.New(message)
	}
	fields := []TJValue{memory.StringValue(code), memory.StringValue(message)}
	return NullValue(), vmSignal{k: "throw", v: memory.alloc(&ArenaObject{Kind: ObjectError, Array: fields})}
}

// Match the native parser: validate the whole spelling before classifying
// overflow, so a long numeric prefix followed by junk is a syntax error.
func checkedDecimal(text string) (int64, error) {
	start := 0
	if len(text) != 0 && (text[0] == '+' || text[0] == '-') {
		start++
	}
	if start == len(text) {
		return 0, strconv.ErrSyntax
	}
	for i := start; i < len(text); i++ {
		if text[i] < '0' || text[i] > '9' {
			return 0, strconv.ErrSyntax
		}
	}
	value, err := strconv.ParseInt(text, 10, 64)
	if err != nil {
		return 0, strconv.ErrRange
	}
	return value, nil
}
