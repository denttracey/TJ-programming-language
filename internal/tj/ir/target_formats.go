package ir

// Canonical grammar widths, identical to sirTargetVerify. GEPs have one or
// more index pairs; call/phi/label are validated as typed record operands.
var canonicalWidths = [...]int{0, 1, 1, 2, 3, 3, 0, 5, 5, 5, 4, 0, 0, 1, 3, 2, 3, 1}

func canonicalShape(kind, n int) bool {
	if kind <= 0 || kind >= len(canonicalWidths) || kind == TargetCall || kind == TargetPhi || kind == TargetLabel {
		return false
	}
	if kind == canonicalGEP {
		return n >= 6 && n%2 == 0
	}
	return n == canonicalWidths[kind]
}
