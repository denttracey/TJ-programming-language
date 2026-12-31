package tj

func isBitwiseBinary(op string) bool {
	switch op {
	case "&", "|", "^", "<<", ">>":
		return true
	}
	return false
}

func isBitwiseAssignment(op string) bool {
	switch op {
	case "&=", "|=", "^=", "<<=", ">>=":
		return true
	}
	return false
}

func bitwiseTypeError(pos Pos, op, left, right string) error {
	if fixedSource(left) || fixedSource(right) {
		return diag(pos, "operator %s requires matching fixed-width integer types (shift count must be int), got %s and %s", op, left, right)
	}
	return diag(pos, "operator %s requires int or int64 operands, got %s and %s", op, left, right)
}
