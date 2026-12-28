package tj

// irUseIndex counts definitions and references in a snapshot of generated IR.
// Include occurrences in comments and strings conservatively. Prefix counts
// remain available for regression comparisons; production uses exact tokens.
type irUseIndex struct{ exact, prefix map[string]int }

func irNameByte(b byte) bool {
	return b >= 'a' && b <= 'z' || b >= 'A' && b <= 'Z' || b >= '0' && b <= '9' || b == '.' || b == '_' || b == '-' || b == '$'
}
func newIRUseIndex(body string) irUseIndex {
	x := irUseIndex{map[string]int{}, map[string]int{}}
	x.adjust(body, 1)
	return x
}

// adjust updates an existing function index for a whole-line edit. Every
// edited chunk ends in a newline (or is empty), so identifiers cannot span
// chunk boundaries. Keep zero entries out of the maps.
// The production passes need exact LLVM identifier occurrences only.
func newExactIRUseIndex(body string) irUseIndex {
	x := irUseIndex{exact: map[string]int{}}
	x.adjust(body, 1)
	return x
}

func (x irUseIndex) adjust(body string, delta int) {
	add := func(m map[string]int, name string) {
		m[name] += delta
		if m[name] == 0 {
			delete(m, name)
		}
	}
	for i := 0; i < len(body); i++ {
		if body[i] != '%' {
			continue
		}
		j := i + 1
		for j < len(body) && irNameByte(body[j]) {
			j++
		}
		if j == i+1 {
			continue
		}
		name := body[i:j]
		add(x.exact, name)
		if x.prefix != nil && len(name) > 2 && name[1] == 'v' {
			for k := 3; k <= len(name); k++ {
				if name[k-1] < '0' || name[k-1] > '9' {
					break
				}
				add(x.prefix, name[:k])
			}
		}
		i = j - 1
	}
}

func (x irUseIndex) rewrite(lines []string, pos int, text string) {
	x.adjust(lines[pos], -1)
	x.adjust(text, 1)
	lines[pos] = text
}
