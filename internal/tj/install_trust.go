package tj

import (
	"os"
	"path/filepath"
	"syscall"
)

// ownedAndPrivate reports whether an entry is owned by the current user or by
// root and cannot be modified by its group or by other users.
func ownedAndPrivate(st os.FileInfo) bool {
	meta, ok := st.Sys().(*syscall.Stat_t)
	if !ok {
		return false
	}
	owner := meta.Uid
	return (owner == uint32(os.Geteuid()) || owner == 0) && st.Mode().Perm()&0o022 == 0
}

// nativeBuildScriptRoots lists where the link script may live, installed
// locations first. The explicit root is only a fallback for source checkouts.
func nativeBuildScriptRoots(resolvedExe, explicit string) []string {
	var roots []string
	if resolvedExe != "" {
		dir := filepath.Dir(resolvedExe)
		roots = append(roots, dir, filepath.Join(dir, "..", "lib", "tj"))
	}
	return append(roots, explicit)
}
