package qualification

import (
	"os"
	"path/filepath"
	"testing"
	"tjlang/internal/tj"
)

func TestLoadProgramImportsRelativeModulesOnce(t *testing.T) {
	dir := t.TempDir()
	if err := os.Mkdir(filepath.Join(dir, "lib"), 0755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(dir, "lib", "math.tj"), []byte("fn twice(x: int) -> int:\n    return x * 2\n"), 0644); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(dir, "lib", "more.tj"), []byte("import \"math\"\nfn thrice(x: int) -> int:\n    return x * 3\n"), 0644); err != nil {
		t.Fatal(err)
	}
	main := "import \"lib/math\"\nimport \"lib/more\"\nfn main() -> int:\n    return twice(2) + thrice(2)\n"
	file := filepath.Join(dir, "main.tj")
	if err := os.WriteFile(file, []byte(main), 0644); err != nil {
		t.Fatal(err)
	}
	p, err := tj.LoadProgram(file)
	if err != nil {
		t.Fatal(err)
	}
	if err = tj.Check(p); err != nil {
		t.Fatal(err)
	}
	count := 0
	for _, s := range p.Stmts {
		if f, ok := s.(tj.FnDecl); ok && f.Name == "twice" {
			count++
		}
	}
	if count != 1 {
		t.Fatalf("expected module to load once, got %d", count)
	}
}

func TestLoadProgramDetectsImportCycles(t *testing.T) {
	dir := t.TempDir()
	os.WriteFile(filepath.Join(dir, "a.tj"), []byte("import \"b\"\n"), 0644)
	os.WriteFile(filepath.Join(dir, "b.tj"), []byte("import \"a\"\n"), 0644)
	if _, err := tj.LoadProgram(filepath.Join(dir, "a.tj")); err == nil {
		t.Fatal("expected cycle error")
	}
}
