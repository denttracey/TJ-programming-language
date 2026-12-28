package tj

import (
	"errors"
	"os"
	"path/filepath"
	"regexp"
	"sort"
	"strconv"
	"strings"
	"sync"
	"time"

	"tjlang/internal/tj/knob"
)

// errStaleCacheEntry marks an entry that is corrupt or was partly evicted. It
// is a cache miss: callers drop the index and rebuild. Unsafe locations
// (symlinks, foreign owners, loose permissions) are never stale; they abort.
var errStaleCacheEntry = errors.New("stale native object cache entry")

const (
	defaultNativeCacheMaxBytes = int64(2) << 30
	nativeCacheMinEvictAge     = time.Hour
	nativeCacheStaleVersionAge = 30 * 24 * time.Hour
)

var (
	nativeCacheBlobName    = regexp.MustCompile(`^blob-[0-9a-f]{64}\.o$`)
	nativeCacheDigestText  = regexp.MustCompile(`^[0-9a-f]{64}$`)
	nativeCacheVersionName = regexp.MustCompile(`^v[0-9]+$`)
	nativeCachePruneOnce   sync.Once
)

// nativeCacheMaxBytes reads TJ_CACHE_MAX_MB. Zero disables size-based eviction.
func nativeCacheMaxBytes() int64 {
	if value := knob.CacheMaxMB.Get(); value != "" {
		if mb, err := strconv.ParseInt(value, 10, 64); err == nil && mb >= 0 && mb <= 1<<40 {
			return mb << 20
		}
	}
	return defaultNativeCacheMaxBytes
}

// pruneNativeCacheOnce trims the cache at most once per process, after a miss
// published a new entry. Housekeeping is best effort and never fails a build.
func pruneNativeCacheOnce(versionDir string) {
	nativeCachePruneOnce.Do(func() {
		_ = pruneNativeCache(versionDir, nativeCacheMaxBytes(), nativeCacheMinEvictAge)
		sweepStaleCacheVersions(filepath.Dir(versionDir), filepath.Base(versionDir), nativeCacheStaleVersionAge)
	})
}

type cachedBlob struct {
	path string
	size int64
	mod  time.Time
}

// pruneNativeCache removes the least recently used blobs until the total is
// within maxBytes, then removes index files whose blob no longer exists. Blobs
// younger than minAge are never removed, so concurrent builds are safe.
func pruneNativeCache(dir string, maxBytes int64, minAge time.Duration) error {
	if maxBytes <= 0 {
		return nil
	}
	entries, err := os.ReadDir(dir)
	if err != nil {
		return err
	}
	var blobs []cachedBlob
	var total int64
	for _, e := range entries {
		if !nativeCacheBlobName.MatchString(e.Name()) {
			continue
		}
		path := filepath.Join(dir, e.Name())
		if trustedCachePath(path, false) != nil {
			continue
		}
		st, err := os.Lstat(path)
		if err != nil {
			continue
		}
		blobs = append(blobs, cachedBlob{path: path, size: st.Size(), mod: st.ModTime()})
		total += st.Size()
	}
	if total > maxBytes {
		sort.Slice(blobs, func(i, j int) bool { return blobs[i].mod.Before(blobs[j].mod) })
		cutoff := time.Now().Add(-minAge)
		for _, b := range blobs {
			if total <= maxBytes {
				break
			}
			if b.mod.After(cutoff) {
				continue
			}
			if os.Remove(b.path) == nil {
				total -= b.size
			}
		}
	}
	return removeDanglingIndexes(dir)
}

func removeDanglingIndexes(dir string) error {
	entries, err := os.ReadDir(dir)
	if err != nil {
		return err
	}
	for _, e := range entries {
		if !strings.HasSuffix(e.Name(), ".index") {
			continue
		}
		path := filepath.Join(dir, e.Name())
		if trustedCachePath(path, false) != nil {
			continue
		}
		raw, err := os.ReadFile(path)
		if err != nil {
			continue
		}
		digest := strings.TrimSuffix(string(raw), "\n")
		if !nativeCacheDigestText.MatchString(digest) {
			continue
		}
		if _, err := os.Lstat(filepath.Join(dir, "blob-"+digest+".o")); os.IsNotExist(err) {
			_ = os.Remove(path)
		}
	}
	return nil
}

// sweepStaleCacheVersions removes owner-controlled vN directories other than
// current that have not changed for minAge, such as caches of older compilers.
func sweepStaleCacheVersions(parent, current string, minAge time.Duration) {
	entries, err := os.ReadDir(parent)
	if err != nil {
		return
	}
	cutoff := time.Now().Add(-minAge)
	for _, e := range entries {
		name := e.Name()
		if name == current || !nativeCacheVersionName.MatchString(name) {
			continue
		}
		path := filepath.Join(parent, name)
		st, err := os.Lstat(path)
		if err != nil || !st.IsDir() || st.ModTime().After(cutoff) {
			continue
		}
		if trustedCachePath(path, true) != nil {
			continue
		}
		_ = os.RemoveAll(path)
	}
}
