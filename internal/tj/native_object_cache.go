package tj

import (
	"crypto/sha256"
	"encoding/hex"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"strings"
	"syscall"
	"time"
)

// Object entries use an input-key index referencing the SHA-256 of complete
// object bytes. The index is published last by rename; incomplete builds never
// become cache hits. This detects corruption, not an attacker with our UID.
func trustedCachePath(path string, directory bool) error {
	st, err := os.Lstat(path)
	if err != nil {
		return err
	}
	meta, ok := st.Sys().(*syscall.Stat_t)
	if !ok || int(meta.Uid) != os.Geteuid() || st.Mode().Perm()&0022 != 0 || (directory && !st.IsDir()) || (!directory && (!st.Mode().IsRegular() || meta.Nlink != 1)) {
		return fmt.Errorf("unsafe native object cache path: %s", path)
	}
	return nil
}
func nativeCacheRoot(root string) (string, error) {
	if err := os.MkdirAll(root, 0700); err != nil {
		return "", err
	}
	if err := trustedCachePath(root, true); err != nil {
		return "", err
	}
	root = filepath.Join(root, "v5")
	if err := os.MkdirAll(root, 0700); err != nil {
		return "", err
	}
	return root, trustedCachePath(root, true)
}
func objectDigest(path string) (string, error) {
	if err := trustedCachePath(path, false); err != nil {
		return "", err
	}
	f, err := os.Open(path)
	if err != nil {
		return "", err
	}
	defer f.Close()
	h := sha256.New()
	if _, err = io.Copy(h, f); err != nil {
		return "", err
	}
	return hex.EncodeToString(h.Sum(nil)), nil
}
func objectCacheLookup(index string) (string, error) {
	if err := trustedCachePath(index, false); err != nil {
		return "", err
	}
	st, err := os.Stat(index)
	if err != nil {
		return "", err
	}
	if st.Size() != 65 {
		return "", fmt.Errorf("%w: invalid native cache index %s", errStaleCacheEntry, index)
	}
	raw, err := os.ReadFile(index)
	if err != nil {
		return "", err
	}
	s := strings.TrimSuffix(string(raw), "\n")
	bytes, err := hex.DecodeString(s)
	if err != nil || len(bytes) != 32 || s != strings.ToLower(s) {
		return "", fmt.Errorf("%w: invalid native cache digest %s", errStaleCacheEntry, index)
	}
	blob := filepath.Join(filepath.Dir(index), "blob-"+s+".o")
	if _, err := os.Lstat(blob); os.IsNotExist(err) {
		return "", fmt.Errorf("%w: missing native cache blob %s", errStaleCacheEntry, blob)
	}
	digest, err := objectDigest(blob)
	if err != nil {
		return "", err
	}
	if digest != s {
		return "", fmt.Errorf("%w: native object cache integrity check failed: %s", errStaleCacheEntry, blob)
	}
	// Recent use keeps an entry alive under size-based eviction.
	now := time.Now()
	_ = os.Chtimes(blob, now, now)
	return blob, nil
}
func objectCachePublish(index, tempObj string) (string, error) {
	if err := os.Chmod(tempObj, 0600); err != nil {
		return "", err
	}
	digest, err := objectDigest(tempObj)
	if err != nil {
		return "", err
	}
	blob := filepath.Join(filepath.Dir(index), "blob-"+digest+".o")
	// Replacing a complete blob with bytes of the same hash is safe even when
	// another compiler is reading it; the index never refers to partial bytes.
	if err := artifactDestination(blob); err != nil {
		return "", err
	}
	if err = os.Rename(tempObj, blob); err != nil {
		return "", err
	}
	if err = atomicArtifact(index, 0600, func(f *os.File) error { _, e := f.WriteString(digest + "\n"); return e }); err != nil {
		return "", err
	}
	blob, err = objectCacheLookup(index)
	if err != nil {
		return "", err
	}
	pruneNativeCacheOnce(filepath.Dir(index))
	return blob, nil
}
