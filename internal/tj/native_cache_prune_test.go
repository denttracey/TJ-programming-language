package tj

import (
	"errors"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

func privateCacheDir(t *testing.T) string {
	t.Helper()
	dir := filepath.Join(t.TempDir(), "cache")
	if err := os.Mkdir(dir, 0o700); err != nil {
		t.Fatal(err)
	}
	return dir
}

// writeBlob creates a blob whose digest is 64 repetitions of 'a'+n (n <= 5).
func writeBlob(t *testing.T, dir string, n, size int, age time.Duration) string {
	t.Helper()
	path := filepath.Join(dir, "blob-"+strings.Repeat(string(rune('a'+n)), 64)+".o")
	if err := os.WriteFile(path, make([]byte, size), 0o600); err != nil {
		t.Fatal(err)
	}
	when := time.Now().Add(-age)
	if err := os.Chtimes(path, when, when); err != nil {
		t.Fatal(err)
	}
	return path
}

func writeIndex(t *testing.T, dir, name, digest string) string {
	t.Helper()
	path := filepath.Join(dir, name)
	if err := os.WriteFile(path, []byte(digest+"\n"), 0o600); err != nil {
		t.Fatal(err)
	}
	return path
}

func TestPruneNativeCacheEvictsOldestAndDanglingIndexes(t *testing.T) {
	dir := privateCacheDir(t)
	oldest := writeBlob(t, dir, 0, 600, 5*time.Hour)
	older := writeBlob(t, dir, 1, 600, 4*time.Hour)
	recent := writeBlob(t, dir, 2, 600, 2*time.Hour)
	fresh := writeBlob(t, dir, 3, 600, time.Minute)
	keep := writeIndex(t, dir, "keep.index", strings.Repeat("c", 64))
	dangling := writeIndex(t, dir, "gone.index", strings.Repeat("a", 64))
	// 2400 bytes against a 1300 byte cap: the two oldest blobs go.
	if err := pruneNativeCache(dir, 1300, time.Hour); err != nil {
		t.Fatal(err)
	}
	for _, gone := range []string{oldest, older} {
		if _, err := os.Lstat(gone); !os.IsNotExist(err) {
			t.Fatalf("expected %s to be evicted", gone)
		}
	}
	for _, kept := range []string{recent, fresh, keep} {
		if _, err := os.Lstat(kept); err != nil {
			t.Fatalf("expected %s to remain: %v", kept, err)
		}
	}
	if _, err := os.Lstat(dangling); !os.IsNotExist(err) {
		t.Fatal("an index whose blob was evicted must be removed")
	}
}

func TestPruneNativeCacheNeverEvictsRecentBlobs(t *testing.T) {
	dir := privateCacheDir(t)
	a := writeBlob(t, dir, 0, 600, time.Minute)
	b := writeBlob(t, dir, 1, 600, 2*time.Minute)
	if err := pruneNativeCache(dir, 100, time.Hour); err != nil {
		t.Fatal(err)
	}
	for _, p := range []string{a, b} {
		if _, err := os.Lstat(p); err != nil {
			t.Fatalf("recent blob %s was evicted", p)
		}
	}
}

func TestPruneNativeCacheZeroDisablesEviction(t *testing.T) {
	dir := privateCacheDir(t)
	old := writeBlob(t, dir, 0, 600, 10*time.Hour)
	if err := pruneNativeCache(dir, 0, time.Hour); err != nil {
		t.Fatal(err)
	}
	if _, err := os.Lstat(old); err != nil {
		t.Fatal("a zero cap must disable eviction")
	}
}

func TestObjectCacheLookupTreatsCorruptionAsStale(t *testing.T) {
	dir := privateCacheDir(t)
	src := filepath.Join(dir, "result.o")
	if err := os.WriteFile(src, []byte("object bytes"), 0o600); err != nil {
		t.Fatal(err)
	}
	index := filepath.Join(dir, "entry.index")
	blob, err := objectCachePublish(index, src)
	if err != nil {
		t.Fatal(err)
	}
	if got, err := objectCacheLookup(index); err != nil || got != blob {
		t.Fatalf("healthy lookup returned %q, %v", got, err)
	}
	if err := os.WriteFile(blob, []byte("tampered"), 0o600); err != nil {
		t.Fatal(err)
	}
	if _, err := objectCacheLookup(index); !errors.Is(err, errStaleCacheEntry) {
		t.Fatalf("a corrupt blob must be stale, got %v", err)
	}
	if err := os.Remove(blob); err != nil {
		t.Fatal(err)
	}
	if _, err := objectCacheLookup(index); !errors.Is(err, errStaleCacheEntry) {
		t.Fatalf("a missing blob must be stale, got %v", err)
	}
	if err := os.WriteFile(index, []byte("short\n"), 0o600); err != nil {
		t.Fatal(err)
	}
	if _, err := objectCacheLookup(index); !errors.Is(err, errStaleCacheEntry) {
		t.Fatalf("an invalid index must be stale, got %v", err)
	}
}

func TestObjectCacheLookupRejectsSymlinkedIndexAsUnsafe(t *testing.T) {
	dir := privateCacheDir(t)
	real := writeIndex(t, dir, "real", strings.Repeat("a", 64))
	link := filepath.Join(dir, "entry.index")
	if err := os.Symlink(real, link); err != nil {
		t.Fatal(err)
	}
	if _, err := objectCacheLookup(link); err == nil || errors.Is(err, errStaleCacheEntry) {
		t.Fatalf("a symlinked index must be a hard failure, got %v", err)
	}
}

func TestSweepStaleCacheVersions(t *testing.T) {
	parent := t.TempDir()
	mk := func(name string, age time.Duration) string {
		dir := filepath.Join(parent, name)
		if err := os.Mkdir(dir, 0o700); err != nil {
			t.Fatal(err)
		}
		when := time.Now().Add(-age)
		if err := os.Chtimes(dir, when, when); err != nil {
			t.Fatal(err)
		}
		return dir
	}
	current := mk("v5", 0)
	oldVersion := mk("v3", 40*24*time.Hour)
	recentVersion := mk("v4", time.Hour)
	other := mk("selfhost-v2", 90*24*time.Hour)
	sweepStaleCacheVersions(parent, "v5", 30*24*time.Hour)
	if _, err := os.Lstat(oldVersion); !os.IsNotExist(err) {
		t.Fatal("an old version directory should be removed")
	}
	for _, kept := range []string{current, recentVersion, other} {
		if _, err := os.Lstat(kept); err != nil {
			t.Fatalf("expected %s to remain: %v", kept, err)
		}
	}
}
