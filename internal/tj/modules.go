package tj

import (
	"fmt"
	"os"
	"path/filepath"
	"strconv"
	"strings"

	"tjlang/internal/tj/knob"
)

// LoadProgram resolves quoted imports relative to the importing file, then
// through TJ_PATH. Imported declarations are merged once in dependency order.
// Import paths may omit the .tj suffix. Cycles are rejected with a useful path.
func LoadProgram(filename string) (*Program, error) {
	abs, err := filepath.Abs(filename)
	if err != nil {
		return nil, err
	}
	state := map[string]int{} // 1 visiting, 2 loaded
	var merged Program
	ctx := newTemplateContext()
	namespaces := map[string]string{} // namespace -> owning canonical file
	private := map[string]bool{}
	moduleNS := map[string]string{}
	var visit func(string, []string) error
	visit = func(path string, stack []string) error {
		path, err = filepath.Abs(path)
		if err != nil {
			return err
		}
		path = filepath.Clean(path)
		if real, e := filepath.EvalSymlinks(path); e == nil {
			path = real
		}
		if state[path] == 2 {
			return nil
		}
		if state[path] == 1 {
			return fmt.Errorf("TJ module import cycle: %s", strings.Join(append(stack, path), " -> "))
		}
		data, e := os.ReadFile(path)
		if e != nil {
			return fmt.Errorf("cannot load TJ module %q: %w", path, e)
		}
		tokens, e := Lex(string(data))
		if e != nil {
			return fmt.Errorf("%s: %w", path, e)
		}
		state[path] = 1
		ownNS := declaredModuleNamespace(tokens)
		if ownNS != "" {
			if owner, ok := namespaces[ownNS]; ok && owner != path {
				return fmt.Errorf("duplicate module namespace %s", ownNS)
			}
			namespaces[ownNS] = path
			moduleNS[path] = ownNS
		}
		if e := registerModulePrivate(tokens, ownNS, private); e != nil {
			return e
		}
		visible := map[string]bool{ownNS: true}
		depth := 0
		aliases := map[string]string{}
		nativeImports := map[string]bool{}
		for i, t := range tokens {
			if t.Kind == "INDENT" {
				depth++
			}
			if t.Kind == "DEDENT" {
				depth--
			}
			if depth != 0 || t.Kind != "import" {
				continue
			}
			if i+1 >= len(tokens) || tokens[i+1].Kind != "STRING" {
				return diag(t.Pos, "import expects a quoted module name")
			}
			imp, e := strconv.Unquote(tokens[i+1].Text)
			if e != nil {
				return e
			}
			if strings.HasPrefix(imp, "native/") {
				name := strings.TrimPrefix(imp, "native/")
				if !nativeModuleKnown(name) {
					return diag(t.Pos, "unknown native module %s", name)
				}
				if i+2 >= len(tokens) || tokens[i+2].Kind != "NEWLINE" {
					return diag(t.Pos, "native import does not accept an alias")
				}
				nativeImports[name] = true
				continue
			}
			target, e := resolveModule(filepath.Dir(path), imp)
			if e != nil {
				return fmt.Errorf("%s: %w", path, e)
			}
			if e = visit(target, append(stack, path)); e != nil {
				return e
			}
			targetPath := filepath.Clean(target)
			if real, e := filepath.EvalSymlinks(targetPath); e == nil {
				targetPath = real
			}
			ns := moduleNS[targetPath]
			if ns != "" {
				visible[ns] = true
			}
			if i+2 < len(tokens) && tokens[i+2].Kind == "IDENT" && tokens[i+2].Text == "as" {
				if i+4 >= len(tokens) || tokens[i+3].Kind != "IDENT" || tokens[i+4].Kind != "NEWLINE" {
					return diag(t.Pos, "import alias requires a single identifier")
				}
				alias := tokens[i+3].Text
				if _, exists := aliases[alias]; exists {
					return diag(t.Pos, "duplicate import alias %s", alias)
				}

				if ns == "" {
					return diag(t.Pos, "import alias requires a named namespace module")
				}
				aliases[alias] = ns
			}

		}
		if err := validateNativeImports(tokens, nativeImports); err != nil {
			return err
		}
		rewritten := rewriteImportAliases(tokens, aliases)
		if e := checkPublicModuleTypes(rewritten, ownNS, private); e != nil {
			return e
		}
		if e := checkModuleVisibility(rewritten, ownNS, visible, private); e != nil {
			return e
		}
		p, e := parseWithTemplates(rewritten, ctx)
		if e != nil {
			return fmt.Errorf("%s: %w", path, e)
		}

		merged.Stmts = append(merged.Stmts, p.Stmts...)
		state[path] = 2
		return nil
	}
	if err = visit(abs, nil); err != nil {
		return nil, err
	}
	merged.templateShapes = ctx.shapes
	if e := ctx.attachGenericMethods(&merged); e != nil {
		return nil, e
	}
	return &merged, nil
}

func resolveModule(base, name string) (string, error) {
	if name == "" {
		return "", fmt.Errorf("empty import path")
	}
	candidates := []string{}
	add := func(root string) {
		p := name
		if !filepath.IsAbs(p) {
			p = filepath.Join(root, p)
		}
		if filepath.Ext(p) == "" {
			candidates = append(candidates, p+".tj")
		}
		candidates = append(candidates, p)
		if filepath.Ext(p) == "" {
			candidates = append(candidates, filepath.Join(p, "mod.tj"), filepath.Join(p, "index.tj"))
		}
	}
	add(base)
	for _, root := range filepath.SplitList(knob.Path.Get()) {
		if root != "" {
			add(root)
		}
	}
	// Built-in library imports resolve beside the compiler automatically.
	// Relative source modules and explicit TJ_PATH still take precedence.
	if strings.HasPrefix(name, "lib/") {
		if exe, err := os.Executable(); err == nil {
			add(filepath.Dir(exe))
			add(filepath.Join(filepath.Dir(exe), "..", "lib", "tj"))
		}
	}
	for _, p := range candidates {
		if st, e := os.Stat(p); e == nil && !st.IsDir() {
			return filepath.Abs(p)
		}
	}
	return "", fmt.Errorf("module %q not found (searched relative to %s and TJ_PATH)", name, base)
}

func declaredModuleNamespace(ts []Token) string {
	depth := 0
	for i, t := range ts {
		if t.Kind == "INDENT" {
			depth++
		}
		if t.Kind == "DEDENT" {
			depth--
		}
		if depth == 0 && t.Kind == "IDENT" && t.Text == "namespace" && i+2 < len(ts) && ts[i+1].Kind == "IDENT" && ts[i+2].Kind == "NEWLINE" {
			return ts[i+1].Text
		}
	}
	return ""
}
func rewriteImportAliases(ts []Token, aliases map[string]string) []Token {
	if len(aliases) == 0 {
		return ts
	}
	out := make([]Token, 0, len(ts))
	depth := 0
	for i := 0; i < len(ts); i++ {
		t := ts[i]
		if t.Kind == "INDENT" {
			depth++
		}
		if t.Kind == "DEDENT" {
			depth--
		}
		if depth == 0 && t.Kind == "import" && i+4 < len(ts) && ts[i+2].Text == "as" && ts[i+2].Kind == "IDENT" {
			out = append(out, t, ts[i+1])
			i += 3
			continue
		}
		if t.Kind == "IDENT" && i+3 < len(ts) && ts[i+1].Kind == ":" && ts[i+2].Kind == ":" && ts[i+3].Kind == "IDENT" {
			if ns, ok := aliases[t.Text]; ok {
				t.Text = ns
			}
		}
		out = append(out, t)
	}
	return out
}

func moduleDeclKind(k string) bool {
	switch k {
	case "fn", "struct", "class", "enum", "interface", "trait", "var":
		return true
	}
	return false
}
func registerModulePrivate(ts []Token, ns string, private map[string]bool) error {
	depth := 0
	for i, t := range ts {
		if t.Kind == "INDENT" {
			depth++
		}
		if t.Kind == "DEDENT" {
			depth--
		}
		if depth == 0 && (t.Kind == "private" || t.Kind == "public") {
			if ns == "" || i+2 >= len(ts) || !moduleDeclKind(ts[i+1].Kind) || ts[i+2].Kind != "IDENT" {
				return diag(t.Pos, "module visibility requires a named namespace declaration")
			}
			if t.Kind == "private" {
				private[namespaceSymbol(ns, ts[i+2].Text)] = true
			}
		}
	}
	return nil
}
func checkModuleVisibility(ts []Token, ns string, visible, private map[string]bool) error {
	for i, t := range ts {
		if t.Kind == "IDENT" && i+3 < len(ts) && ts[i+1].Kind == ":" && ts[i+2].Kind == ":" && ts[i+3].Kind == "IDENT" {
			if !visible[t.Text] {
				return diag(t.Pos, "namespace %s is not directly imported", t.Text)
			}
			if t.Text != ns && private[namespaceSymbol(t.Text, ts[i+3].Text)] {
				return diag(t.Pos, "private module symbol %s::%s", t.Text, ts[i+3].Text)
			}
		}
	}
	return nil
}

// Explicit exported signatures cannot expose a private nominal declaration.
// Function bodies and private class members may use implementation types.
func checkPublicModuleTypes(ts []Token, ns string, private map[string]bool) error {
	if ns == "" {
		return nil
	}
	depth := 0
	exported := false
	aggregate := false
	for i := 0; i < len(ts); {
		if ts[i].Kind == "INDENT" {
			depth++
			i++
			continue
		}
		if ts[i].Kind == "DEDENT" {
			depth--
			i++
			continue
		}
		start := i
		for i < len(ts) && ts[i].Kind != "NEWLINE" && ts[i].Kind != "EOF" {
			i++
		}
		line := ts[start:i]
		i++
		if len(line) == 0 {
			continue
		}
		j := 0
		hidden := line[0].Kind == "private" || line[0].Kind == "protected"
		if hidden || line[0].Kind == "public" {
			j++
		}
		if j >= len(line) {
			continue
		}
		if depth == 0 {
			exported = !hidden && moduleDeclKind(line[j].Kind)
			aggregate = exported && line[j].Kind != "fn" && line[j].Kind != "var"
		}
		if !exported || (depth != 0 && !(depth == 1 && aggregate && !hidden)) {
			continue
		}
		end := len(line)
		if depth == 0 && line[j].Kind == "var" {
			if j+2 >= end || line[j+2].Kind != ":" {
				return diag(line[j].Pos, "public module global requires explicit type")
			}
			for k := j + 3; k < end; k++ {
				if line[k].Kind == "=" {
					end = k
					break
				}
			}
		}
		for k := j; k+3 < end; k++ {
			if line[k].Kind == "IDENT" && line[k+1].Kind == ":" && line[k+2].Kind == ":" && line[k+3].Kind == "IDENT" && private[namespaceSymbol(line[k].Text, line[k+3].Text)] {
				return diag(line[k].Pos, "public declaration exposes private module type %s::%s", line[k].Text, line[k+3].Text)
			}
		}
	}
	return nil
}
