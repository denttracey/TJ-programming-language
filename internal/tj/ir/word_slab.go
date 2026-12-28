package ir

// wordSlab owns append-only numeric operand storage. A capped view cannot
// append into the next instruction's range. Old chunks are retained only by
// live instruction slices, not by a list of all former backing allocations.
// Each mutable graph owns its insertion cursor; copies may share read-only
// old spans until an optimizer replaces them.
type wordSlab[T ~int32 | ~int | ~uint32] struct {
	tail []T
	next int
}

func (a *wordSlab[T]) copy(src []T) []T {
	dst := a.reserve(len(src))
	copy(dst, src)
	return dst
}

func (a *wordSlab[T]) reserve(n int) []T {
	if n == 0 {
		return nil
	}
	if cap(a.tail)-len(a.tail) < n {
		size := a.next
		if size < 16 {
			size = 16
		}
		if size < n {
			size = n
		}
		a.tail = make([]T, 0, size)
		if size < 1024 {
			a.next = size * 2
			if a.next > 1024 {
				a.next = 1024
			}
		} else {
			a.next = 1024
		}
	}
	start := len(a.tail)
	a.tail = a.tail[:start+n]
	return a.tail[start : start+n : start+n]
}
