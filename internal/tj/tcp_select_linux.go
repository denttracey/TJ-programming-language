package tj

import "syscall"

func tjSelect(n int, r, w, e *syscall.FdSet, t *syscall.Timeval) error {
	_, err := syscall.Select(n, r, w, e, t)
	return err
}
