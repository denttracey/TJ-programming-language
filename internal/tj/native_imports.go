package tj

import "strings"

// Native capability imports are lexical to a source file, not inherited by
// its importers. Registry-owned application names are reserved as unqualified identifiers.
// The scan operates on tokens before any template expansion.
func validateNativeImports(tokens []Token, imports map[string]bool) error {
	for i, t := range tokens {
		if t.Kind == "FSTRING" {
			if err := validateNativeInterpolation(t, imports); err != nil {
				return err
			}
		}
		if t.Kind != "IDENT" {
			continue
		}
		if i > 0 && (tokens[i-1].Kind == "." || (i > 1 && tokens[i-1].Kind == ":" && tokens[i-2].Kind == ":")) {
			continue
		}
		if module := nativeRequiredModule(t.Text); module != "" && !imports[module] {
			return diag(t.Pos, "%s requires import \"native/%s\"", t.Text, module)
		}
	}
	return nil
}

// The interpolation lexer stores the full literal as one token. Apply the
// same import check to each actual expression (not escaped brace text).
func validateNativeInterpolation(t Token, imports map[string]bool) error {
	if len(t.Text) < 2 {
		return nil
	}
	raw := t.Text[1 : len(t.Text)-1]
	for i := 0; i < len(raw); {
		ch := raw[i]
		if i+1 < len(raw) && (ch == '\\' || ((ch == '{' || ch == '}') && raw[i+1] == ch)) {
			i += 2
			continue
		}
		if ch != '{' {
			i++
			continue
		}
		start := i + 1
		i = start
		for i < len(raw) && raw[i] != '}' && raw[i] != '{' {
			i++
		}
		if i == len(raw) || raw[i] != '}' {
			return nil
		}
		inner, err := Lex(strings.TrimSpace(raw[start:i]))
		if err != nil {
			return nil
		}
		for j := range inner {
			inner[j].Pos = t.Pos
		}
		if err := validateNativeImports(inner, imports); err != nil {
			return err
		}
		i++
	}
	return nil
}
