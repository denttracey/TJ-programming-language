package knob

import (
	"go/ast"
	"go/parser"
	"go/token"
	"io/fs"
	"os"
	"path/filepath"
	"strconv"
	"strings"
	"testing"
)

const knobPackage = "tjlang/internal/tj/knob"

func TestSettingReadsCurrentEnvironment(t *testing.T) {
	for _, value := range []string{"7", "", "0"} {
		t.Setenv("TJ_CACHE_MAX_MB", value)
		if got := CacheMaxMB.Get(); got != value {
			t.Fatalf("TJ_CACHE_MAX_MB = %q, want %q", got, value)
		}
	}
}

func TestRegistryDocumentation(t *testing.T) {
	doc, err := os.ReadFile("../../../docs/COMPILER.md")
	if err != nil {
		t.Fatal(err)
	}
	rows := strings.Builder{}
	names := map[string]bool{}
	for key, spec := range specs {
		if !strings.HasPrefix(spec.name, "TJ_") || spec.purpose == "" || names[spec.name] {
			t.Fatalf("invalid or duplicate entry at key %d: %+v", key, spec)
		}
		names[spec.name] = true
		rows.WriteString("| `" + spec.name + "` | " + spec.purpose + " |\n")
	}
	_, section, ok := strings.Cut(string(doc), "\n## Compiler environment settings\n")
	if !ok {
		t.Fatal("docs/COMPILER.md is missing the compiler environment settings section")
	}
	_, table, ok := strings.Cut(section, "|---|---|\n")
	body, _, _ := strings.Cut(table, "\n\n")
	if !ok || body+"\n" != rows.String() {
		t.Fatal("update the settings table in docs/COMPILER.md")
	}
}

// importName resolves the local name for a package, including aliases. Dot
// imports would hide the source of calls from this selector-based check.
func importName(t *testing.T, file *ast.File, path string) string {
	t.Helper()
	for _, spec := range file.Imports {
		p, err := strconv.Unquote(spec.Path.Value)
		if err != nil || p != path {
			continue
		}
		if spec.Name == nil {
			return filepath.Base(path)
		}
		if spec.Name.Name == "." {
			t.Errorf("avoid dot imports of %s", path)
		}
		return spec.Name.Name
	}
	return ""
}

// Dynamic lookups here implement user-program getEnv, the subprocess
// environment allowlist, the SDK cache fingerprint, and the registry itself.
func dynamicReadAllowed(path, fn string) bool {
	switch path {
	case "internal/tj/llvm.go":
		return fn == "nativeToolchainEnv" || fn == "CompileNativeWithConfig"
	case "internal/tj/vm.go":
		return fn == "call"
	case "internal/tj/knob/knob.go":
		return fn == "Get"
	}
	return false
}

func TestCompilerEnvironmentAccess(t *testing.T) {
	root := os.DirFS("../../..")
	declared, used := map[string]bool{}, map[string]bool{}
	for _, dir := range []string{"internal", "cmd"} {
		err := fs.WalkDir(root, dir, func(path string, d fs.DirEntry, err error) error {
			if err != nil || d.IsDir() || !strings.HasSuffix(path, ".go") || strings.HasSuffix(path, "_test.go") {
				return err
			}
			src, err := fs.ReadFile(root, path)
			if err != nil {
				return err
			}
			fset := token.NewFileSet()
			file, err := parser.ParseFile(fset, path, src, parser.SkipObjectResolution)
			if err != nil {
				return err
			}
			osName, knobName := importName(t, file, "os"), importName(t, file, knobPackage)
			if path == "internal/tj/knob/knob.go" {
				// Every keyed entry in specs names a setting.
				ast.Inspect(file, func(n ast.Node) bool {
					v, ok := n.(*ast.ValueSpec)
					if ok && len(v.Names) == 1 && v.Names[0].Name == "specs" {
						for _, el := range v.Values[0].(*ast.CompositeLit).Elts {
							k := el.(*ast.KeyValueExpr).Key.(*ast.Ident)
							declared[k.Name] = true
						}
					}
					return true
				})
			}
			for _, decl := range file.Decls {
				fn := ""
				if d, ok := decl.(*ast.FuncDecl); ok {
					fn = d.Name.Name
				}
				ast.Inspect(decl, func(n ast.Node) bool {
					if s, ok := n.(*ast.SelectorExpr); ok {
						if pkg, ok := s.X.(*ast.Ident); ok && pkg.Name == knobName {
							used[s.Sel.Name] = true
						}
					}
					call, ok := n.(*ast.CallExpr)
					if !ok || len(call.Args) != 1 {
						return true
					}
					s, ok := call.Fun.(*ast.SelectorExpr)
					if !ok || (s.Sel.Name != "Getenv" && s.Sel.Name != "LookupEnv") {
						return true
					}
					pkg, ok := s.X.(*ast.Ident)
					if !ok || pkg.Name != osName {
						return true
					}
					if lit, ok := call.Args[0].(*ast.BasicLit); ok && lit.Kind == token.STRING {
						key, _ := strconv.Unquote(lit.Value)
						if !strings.HasPrefix(key, "TJ_") {
							return true
						}
					} else if dynamicReadAllowed(path, fn) {
						return true
					}
					t.Errorf("%s: use a registered setting or document the dynamic lookup", fset.Position(call.Pos()))
					return true
				})
			}
			return nil
		})
		if err != nil {
			t.Fatal(err)
		}
	}
	if len(declared) != len(specs) {
		t.Fatalf("found %d named settings, expected %d", len(declared), len(specs))
	}
	for name := range declared {
		if !used[name] {
			t.Errorf("unused setting %s", name)
		}
	}
}
