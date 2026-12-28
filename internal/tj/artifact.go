package tj

import (
	"fmt"
	"io"
	"os"
	"path/filepath"
)

// PublishArtifact stages the entire artifact on the destination filesystem and
// commits with rename. Never open the existing destination for writes. Parent
// directories and the caller's own UID are the trust boundary.
func PublishArtifact(source, destination string, mode os.FileMode) error {
	in, err := os.Open(source)
	if err != nil {
		return err
	}
	defer in.Close()
	if st, e := in.Stat(); e != nil || !st.Mode().IsRegular() {
		return fmt.Errorf("artifact source is not a regular file")
	}
	return atomicArtifact(destination, mode, func(out *os.File) error { _, e := io.Copy(out, in); return e })
}
func WriteArtifact(destination string, data []byte) error {
	return atomicArtifact(destination, 0644, func(out *os.File) error { _, e := out.Write(data); return e })
}
func artifactDestination(path string) error {
	st, err := os.Lstat(path)
	if os.IsNotExist(err) {
		return nil
	}
	if err != nil {
		return err
	}
	if !st.Mode().IsRegular() {
		return fmt.Errorf("artifact destination must be a regular file or absent: %s", path)
	}
	return nil
}
func atomicArtifact(path string, mode os.FileMode, write func(*os.File) error) error {
	if err := artifactDestination(path); err != nil {
		return err
	}
	out, err := os.CreateTemp(filepath.Dir(path), ".tj-artifact-*")
	if err != nil {
		return err
	}
	defer os.Remove(out.Name())
	defer out.Close()
	if err = write(out); err != nil {
		return err
	}
	if err = out.Chmod(mode); err != nil {
		return err
	}
	// Executables must survive a crash right after the rename. A lost cache
	// index is merely rebuilt, so non-executable artifacts skip the flush.
	durable := mode&0o111 != 0
	if durable {
		if err = out.Sync(); err != nil {
			return err
		}
	}
	if err = out.Close(); err != nil {
		return err
	}
	if err = artifactDestination(path); err != nil {
		return err
	}
	// Rename replaces the directory entry, never a symlink's referent.
	if err = os.Rename(out.Name(), path); err != nil {
		return err
	}
	if durable {
		syncDirectory(filepath.Dir(path))
	}
	return nil
}

// syncDirectory flushes a directory entry on a best-effort basis. Some file
// systems reject fsync on directories; that is not an error for publication.
func syncDirectory(dir string) {
	d, err := os.Open(dir)
	if err != nil {
		return
	}
	_ = d.Sync()
	_ = d.Close()
}
