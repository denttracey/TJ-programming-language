package tj

import "fmt"

// Opt-in named module namespace. Only top-level declarations are renamed;
// references must be explicitly qualified with ns::name (including internally).
// The existing quoted import loader still determines which files are visible.
func namespaceSymbol(ns, name string) string {
	return fmt.Sprintf("__tj_local_ns_%d_%s_%s", len(ns), ns, name)
}
func namespaceTokens(ts []Token) ([]Token, error) {
	ns := ""
	skip := -1
	depth := 0
	seenDecl := false
	needs := false
	for i, t := range ts {
		if t.Kind == "INDENT" {
			depth++
		}
		if t.Kind == "DEDENT" {
			depth--
		}
		if t.Kind == ":" && i+1 < len(ts) && ts[i+1].Kind == ":" {
			needs = true
		}
		if depth != 0 {
			continue
		}
		if t.Kind == "IDENT" && t.Text == "namespace" && (i == 0 || ts[i-1].Kind == "NEWLINE" || ts[i-1].Kind == "DEDENT") {
			if seenDecl || ns != "" || i+2 >= len(ts) || ts[i+1].Kind != "IDENT" || ts[i+2].Kind != "NEWLINE" {
				return nil, diag(t.Pos, "namespace must be a single name before declarations")
			}
			ns = ts[i+1].Text
			skip = i
			needs = true
		}
		switch t.Kind {
		case "fn", "struct", "enum", "interface", "class", "trait", "let", "var":
			seenDecl = true
		}
	}
	if !needs {
		return ts, nil
	}
	var out []Token
	depth = 0
	for i := 0; i < len(ts); i++ {
		if i == skip {
			i += 2
			continue
		}
		t := ts[i]
		if t.Kind == "INDENT" {
			depth++
		}
		if t.Kind == "DEDENT" {
			depth--
		}
		if ns != "" && depth == 0 {
			if t.Kind == "public" || t.Kind == "private" {
				if i+2 >= len(ts) || !moduleDeclKind(ts[i+1].Kind) || ts[i+2].Kind != "IDENT" {
					return nil, diag(t.Pos, "module visibility requires a named namespace declaration")
				}
				continue
			}
			switch t.Kind {
			case "fn", "struct", "enum", "interface", "class", "trait", "var":
				if i+1 >= len(ts) || ts[i+1].Kind != "IDENT" {
					return nil, diag(t.Pos, "expected namespace declaration name")
				}
				if ts[i+1].Text == "main" {
					return nil, diag(t.Pos, "namespace modules cannot declare main")
				}
				out = append(out, t)
				i++
				t = ts[i]
				t.Text = namespaceSymbol(ns, t.Text)
				out = append(out, t)
				continue
			case "let":
				return nil, diag(t.Pos, "namespace modules require mutable globals or named declarations")
			}
		}
		if t.Kind == "IDENT" && i+3 < len(ts) && ts[i+1].Kind == ":" && ts[i+2].Kind == ":" && ts[i+3].Kind == "IDENT" {
			t.Text = namespaceSymbol(t.Text, ts[i+3].Text)
			i += 3
		}
		out = append(out, t)
	}
	return out, nil
}
