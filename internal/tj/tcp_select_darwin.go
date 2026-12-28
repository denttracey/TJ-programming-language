package tj

import "syscall"

func tjSelect(n int, r, w, e *syscall.FdSet, t *syscall.Timeval) error {
	return syscall.Select(n, r, w, e, t)
}
