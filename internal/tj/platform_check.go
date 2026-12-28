//go:build !linux && !darwin

package tj

// TJ currently supports only Linux and macOS: the VM, the socket layer and the
// native cache rely on Unix system calls. Building elsewhere fails here with a
// readable error instead of a long list of unrelated undefined symbols.
var _ = tjSupportsOnlyLinuxAndMacOS
