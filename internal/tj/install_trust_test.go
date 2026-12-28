package tj

import (
	"os"
	"path/filepath"
	"testing"
)

func TestNativeBuildScriptRootsPreferInstallation(t *testing.T) {
	roots := nativeBuildScriptRoots("/opt/tj/bin/tjc", "/home/dev/tj-src")
	want := []string{"/opt/tj/bin", "/opt/tj/lib/tj", "/home/dev/tj-src"}
	if len(roots) != len(want) {
		t.Fatalf("got %v, want %v", roots, want)
	}
	for i := range want {
		if roots[i] != want[i] {
			t.Fatalf("root %d: got %q, want %q", i, roots[i], want[i])
		}
	}
	if only := nativeBuildScriptRoots("", "/x"); len(only) != 1 || only[0] != "/x" {
		t.Fatalf("without an executable only the explicit root remains, got %v", only)
	}
}

func TestInstallationRejectsGroupWritableScript(t *testing.T) {
	root := t.TempDir()
	script := writeLinkScript(t, root)
	if got := trustedInstallationFile(root, "dist/scripts/link-native.sh"); got == "" {
		t.Fatal("a private script must be accepted")
	}
	if err := os.Chmod(script, 0o770); err != nil {
		t.Fatal(err)
	}
	if got := trustedInstallationFile(root, "dist/scripts/link-native.sh"); got != "" {
		t.Fatalf("a group-writable script was accepted: %s", got)
	}
}

func TestInstallationRejectsWritableDirectory(t *testing.T) {
	root := t.TempDir()
	writeLinkScript(t, root)
	dir := filepath.Join(root, "dist", "scripts")
	if err := os.Chmod(dir, 0o777); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = os.Chmod(dir, 0o700) })
	if got := trustedInstallationFile(root, "dist/scripts/link-native.sh"); got != "" {
		t.Fatalf("a world-writable directory was accepted: %s", got)
	}
}
