package tj

import (
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func writeLinkScript(t *testing.T, root string) string {
	t.Helper()
	dir := filepath.Join(root, "dist", "scripts")
	if err := os.MkdirAll(dir, 0o700); err != nil {
		t.Fatal(err)
	}
	script := filepath.Join(dir, "link-native.sh")
	if err := os.WriteFile(script, []byte("#!/bin/sh\nexit 0\n"), 0o700); err != nil {
		t.Fatal(err)
	}
	return script
}

// A link script in the project being built must never be selected.
func TestNativeBuildScriptIgnoresCurrentDirectory(t *testing.T) {
	project := t.TempDir()
	planted := writeLinkScript(t, project)
	old, err := os.Getwd()
	if err != nil {
		t.Fatal(err)
	}
	if err := os.Chdir(project); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = os.Chdir(old) })
	t.Setenv("TJ_BUILD_SCRIPTS_ROOT", "")
	got := nativeBuildScript()
	if got == planted || (got != "" && strings.HasPrefix(got, project+string(os.PathSeparator))) {
		t.Fatalf("selected a script from the current directory: %s", got)
	}
}

// An explicit absolute installation root is honored; a relative one is not.
func TestNativeBuildScriptExplicitRoot(t *testing.T) {
	install := t.TempDir()
	want := writeLinkScript(t, install)
	want, err := filepath.EvalSymlinks(want)
	if err != nil {
		t.Fatal(err)
	}
	t.Setenv("TJ_BUILD_SCRIPTS_ROOT", install)
	if got := nativeBuildScript(); got != want {
		t.Fatalf("explicit root: got %q, want %q", got, want)
	}
	project := t.TempDir()
	writeLinkScript(t, project)
	old, _ := os.Getwd()
	if err := os.Chdir(project); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = os.Chdir(old) })
	t.Setenv("TJ_BUILD_SCRIPTS_ROOT", ".")
	if got := nativeBuildScript(); got != "" && strings.HasPrefix(got, project+string(os.PathSeparator)) {
		t.Fatalf("a relative root must be ignored, got %s", got)
	}
}

func TestNativeInstallationRejectsAssetRedirection(t *testing.T) {
	root := t.TempDir()
	external := writeLinkScript(t, t.TempDir())
	planted := writeLinkScript(t, root)
	if err := os.Remove(planted); err != nil {
		t.Fatal(err)
	}
	if err := os.Symlink(external, planted); err != nil {
		t.Fatal(err)
	}
	if got := trustedInstallationFile(root, "dist/scripts/link-native.sh"); got != "" {
		t.Fatalf("escaped file: %s", got)
	}
	if err := os.Remove(planted); err != nil {
		t.Fatal(err)
	}
	if err := os.Mkdir(planted, 0700); err != nil {
		t.Fatal(err)
	}
	if got := trustedInstallationFile(root, "dist/scripts/link-native.sh"); got != "" {
		t.Fatalf("directory accepted: %s", got)
	}
	if err := os.RemoveAll(filepath.Join(root, "dist")); err != nil {
		t.Fatal(err)
	}
	if err := os.Symlink(filepath.Dir(filepath.Dir(external)), filepath.Join(root, "dist")); err != nil {
		t.Fatal(err)
	}
	if got := trustedInstallationFile(root, "dist/scripts/link-native.sh"); got != "" {
		t.Fatalf("redirected directory: %s", got)
	}
}

func TestNativeToolchainEnv(t *testing.T) {
	t.Setenv("LD_PRELOAD", "project.so")
	t.Setenv("PATH", "/usr/bin:/bin")
	env, err := nativeToolchainEnv()
	if err != nil {
		t.Fatal(err)
	}
	for _, entry := range env {
		if strings.HasPrefix(entry, "LD_PRELOAD=") {
			t.Fatal("loader injection propagated")
		}
	}
	for _, path := range []string{"", ".:/usr/bin", "/usr/bin:", ":/usr/bin", "/usr/bin::/bin", "tools:/bin"} {
		t.Setenv("PATH", path)
		if _, err := nativeToolchainEnv(); err == nil {
			t.Fatalf("accepted unsafe PATH %q", path)
		}
	}
}

func TestCompilerPrivateWorkspaceVM(t *testing.T) {
	root := t.TempDir()
	t.Setenv("TMPDIR", root)
	v, err := NewVM(&Bytecode{Version: 2})
	if err != nil {
		t.Fatal(err)
	}
	result, err := v.call("compilerBuildTempDir", nil, Pos{1, 1})
	if err != nil {
		t.Fatal(err)
	}
	path, _ := v.memory.String(result.S)
	st, err := os.Stat(path)
	if err != nil || !st.IsDir() || st.Mode().Perm() != 0700 {
		t.Fatalf("private workspace: %q %v", path, err)
	}
	if err := os.WriteFile(filepath.Join(path, "program.ll"), []byte("fixture"), 0600); err != nil {
		t.Fatal(err)
	}
	if err := v.Run(); err != nil {
		t.Fatal(err)
	}
	if _, err := os.Stat(path); !os.IsNotExist(err) {
		t.Fatalf("workspace left behind: %v", err)
	}
	t.Setenv("TMPDIR", ".")
	result, err = v.call("compilerBuildTempDir", nil, Pos{1, 1})
	if err != nil {
		t.Fatal(err)
	}
	path, _ = v.memory.String(result.S)
	if path != "" {
		t.Fatalf("relative TMPDIR accepted: %q", path)
	}
}
