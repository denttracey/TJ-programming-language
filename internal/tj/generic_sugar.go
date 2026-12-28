package tj

import (
	"fmt"
	"strings"
)

// Built-in sum types are declared on demand by the parser. Generated
// identifiers remain reserved, and lowerEnums merges module duplicates.
type sumDeclarations struct {
	enums []EnumDecl
	seen  map[string]bool
}

func (p *Parser) sumName(t Token) (string, error) {
	if (t.Text != "Option" && t.Text != "Result") || !p.match("[") {
		return t.Text, nil
	}
	a, err := p.typeName()
	if err != nil {
		return "", err
	}
	if a == "void" {
		return "", diag(t.Pos, "void generic argument")
	}
	b := ""
	if t.Text == "Result" {
		if _, err = p.need(",", "expected ',' in Result type"); err != nil {
			return "", err
		}
		b, err = p.typeName()
		if err != nil {
			return "", err
		}
		if b == "void" {
			return "", diag(t.Pos, "void generic argument")
		}
	}
	if _, err = p.need("]", "expected ']' after generic type"); err != nil {
		return "", err
	}
	return p.sums.declare(t, a, b), nil
}

func (g *sumDeclarations) declare(t Token, a, b string) string {
	name := fmt.Sprintf("__tj_local_generic_%s_%x_%x", t.Text, a, b)
	if g.seen == nil {
		g.seen = map[string]bool{}
	}
	if !g.seen[name] {
		g.seen[name] = true
		vs := []EnumVariant{{Name: "Some", Params: []Param{{Name: "value", Type: a, Binding: new(int)}}}, {Name: "None"}}
		if t.Text == "Result" {
			vs = []EnumVariant{{Name: "Ok", Params: []Param{{Name: "value", Type: a, Binding: new(int)}}}, {Name: "Err", Params: []Param{{Name: "error", Type: b, Binding: new(int)}}}}
		}
		g.enums = append(g.enums, EnumDecl{base: base{t.Pos}, Name: name, Variants: vs})
	}
	return name
}
func isGenericInstance(name string) bool { return strings.HasPrefix(name, "__tj_local_generic_") }
