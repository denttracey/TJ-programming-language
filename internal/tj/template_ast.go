package tj

import (
	"fmt"
	"strings"
)

// AST specialization is initially restricted to free functions whose source
// grammar can be parsed without dependent generic applications. All type
// positions are distinct from value identifiers; the cloned AST is checked
// normally and no mutable checker annotations are shared between instances.
func templateASTCandidate(body []Token) bool {
	if len(body) < 3 || len(body) > 4096 {
		return false
	}
	owner := body[0].Kind
	if owner != "fn" && owner != "struct" && owner != "enum" && owner != "class" && owner != "interface" {
		return false
	}
	class := owner == "class" || owner == "interface"
	depth := 0
	for i, t := range body {
		switch t.Kind {
		case "INDENT":
			depth++
		case "DEDENT":
			depth--
		case "?", "FSTRING", "extends", "implements", "with":
			return false
		case "enum", "class", "struct", "interface", "trait":
			if i != 0 {
				return false
			}
		case "fn":
			if i != 0 && !(class && depth == 1) {
				return false
			}
		case "catch":
			if i+2 >= len(body) || body[i+2].Kind != ":" || i+3 >= len(body) || body[i+3].Kind != "NEWLINE" {
				return false
			}
		case "let", "var":
			if _, n := tupleTargets(body, i+1); n > 0 {
				return false
			}
		}
		if t.Kind == "IDENT" {
			if _, n := tupleTargets(body, i); n > 0 {
				return false
			}
		}
		if t.Kind == "IDENT" && t.Text != "map" && i+1 < len(body) && body[i+1].Kind == "[" {
			// A single literal index is an expression, not a type application.
			if i+3 >= len(body) || (body[i+2].Kind != "NUMBER" && body[i+2].Kind != "STRING") || body[i+3].Kind != "]" {
				return false
			}
		}
		if t.Kind == "IDENT" && (t.Text == "fnref" || t.Text == "bind" || t.Text == "finally") {
			return false
		}
	}
	return true
}

// Exact self applications are a declaration-local AST reference, not a new
// specialization request. Other applications remain on the existing worklist.
const templateASTSelf = "__tj_local_ast_self"
const templateASTDependency = "__tj_local_ast_dep_"

type templateASTApplication struct {
	owner  Token
	slots  []int
	marker string
}

// Capture a restricted explicit dependent application as a declaration-local
// reference. Only previously declared owners and lists of formal type slots
// qualify. Everything else keeps the original compatibility path.
func (c *templateContext) astApplications(body []Token, params []string) ([]Token, []templateASTApplication) {
	slots := map[string]int{}
	for i, p := range params {
		slots[p] = i + 1
	}
	var deps []templateASTApplication
	out := make([]Token, 0, len(body))
	for i := 0; i < len(body); i++ {
		t := body[i]
		d, known := c.defs[t.Text]
		if i >= 2 && t.Kind == "IDENT" && known && body[i-1].Kind != "." && i+1 < len(body) && body[i+1].Kind == "[" {
			end := i + 2*len(d.params) + 1
			if end < len(body) && len(d.params) > 0 && body[end].Kind == "]" {
				app := templateASTApplication{owner: t, marker: fmt.Sprintf("%s%d", templateASTDependency, len(deps))}
				for j := range d.params {
					v := body[i+2+j*2]
					if v.Kind != "IDENT" || slots[v.Text] == 0 || (j > 0 && body[i+1+j*2].Kind != ",") {
						break
					}
					app.slots = append(app.slots, slots[v.Text]-1)
				}
				if len(app.slots) == len(d.params) {
					// A function template must occur as an explicit call.
					if d.body[0].Kind != "fn" || (end+1 < len(body) && body[end+1].Kind == "(") {
						deps = append(deps, app)
						t.Text = app.marker
						out = append(out, t)
						i = end
						continue
					}
				}
			}
		}
		out = append(out, t)
	}
	if len(deps) == 0 {
		return body, nil
	}
	return out, deps
}

func (c *templateContext) resolveASTApplications(d sourceTemplate, args [][]Token, pending *[][]Token) (map[string]string, error) {
	bindings := map[string]string{}
	for _, app := range d.dependencies {
		ts := []Token{{"[", "[", app.owner.Pos}}
		for j, slot := range app.slots {
			if j > 0 {
				ts = append(ts, Token{",", ",", app.owner.Pos})
			}
			ts = append(ts, args[slot]...)
		}
		ts = append(ts, Token{"]", "]", app.owner.Pos})
		i := 0
		name, err := c.instantiate(app.owner, ts, &i, pending)
		if err != nil {
			return nil, err
		}
		bindings[app.marker] = name
	}
	return bindings, nil
}

func templateSelfReferences(body []Token, params []string) []Token {
	if len(body) < 3 || len(params) == 0 {
		return body
	}
	name := body[1].Text
	out := make([]Token, 0, len(body))
	for i := 0; i < len(body); i++ {
		t := body[i]
		if i >= 2 && t.Kind == "IDENT" && t.Text == name && body[i-1].Kind != "." && i+2*len(params)+1 < len(body) && body[i+1].Kind == "[" {
			end := i + 2*len(params) + 1
			exact := body[end].Kind == "]"
			for j, p := range params {
				exact = exact && body[i+2+j*2].Kind == "IDENT" && body[i+2+j*2].Text == p
				if j > 0 {
					exact = exact && body[i+1+j*2].Kind == ","
				}
			}
			// The function form must be a direct call, not a value index.
			if body[0].Kind == "fn" {
				exact = exact && end+1 < len(body) && body[end+1].Kind == "("
			}
			if exact {
				t.Text = templateASTSelf
				out = append(out, t)
				i = end
				continue
			}
		}
		out = append(out, t)
	}
	return out
}

func parseTemplateAST(body []Token, params []string) *FnDecl {
	for _, p := range params {
		if p == "int64" || p == "float" || p == "map" {
			return nil
		}
	}
	body = templateSelfReferences(body, params)
	if !templateASTCandidate(body) {
		return nil
	}
	p := Parser{ts: append(append([]Token{}, body...), Token{"EOF", "", body[0].Pos})}
	s, e := p.statement()
	if e != nil || !p.check("EOF") || len(p.sums.enums) != 0 {
		return nil
	}
	f, ok := s.(FnDecl)
	if !ok {
		return nil
	}
	return &f
}

// Materialize structural sum descriptors before interning a nested argument.
// The existing witness emits the actual enum declaration exactly once later.
func (c *templateContext) canonicalTemplateType(a []Token, pos Pos) (string, bool) {
	p := Parser{ts: append(append([]Token{}, a...), Token{"EOF", "", pos})}
	t, e := p.typeName()
	for _, d := range p.sums.enums {
		registerSumShape(c, d)
	}
	return t, e == nil && p.check("EOF")
}

func (c *templateContext) specializeAST(d sourceTemplate, name string, args [][]Token, extra ...map[string]string) (FnDecl, bool) {
	if d.ast == nil {
		return FnDecl{}, false
	}
	bindings := map[string]string{templateASTSelf: name}
	for _, x := range extra {
		for k, v := range x {
			bindings[k] = v
		}
	}
	for i, a := range args {
		t, ok := c.canonicalTemplateType(a, d.body[0].Pos)
		if !ok {
			return FnDecl{}, false
		}
		bindings[d.params[i]] = t
	}
	// Dependent generic calls and type-parameter constructors still use the
	// legacy worklist until their own AST nodes are available.
	for _, call := range d.calls {
		if _, ok := c.defs[call]; ok {
			return FnDecl{}, false
		}
		if _, ok := bindings[call]; ok {
			return FnDecl{}, false
		}
	}
	f := *d.ast
	f.Name = name
	f.Ret = templateASTType(f.Ret, bindings)
	f.Params = append([]Param{}, f.Params...)
	for i := range f.Params {
		f.Params[i].Binding = new(int)
		f.Params[i].Type = templateASTType(f.Params[i].Type, bindings)
		f.Params[i].Default = cloneTemplateExpr(f.Params[i].Default, bindings)
	}
	f.Body = cloneTemplateStmts(f.Body, bindings)
	return f, true
}
func templateASTType(t string, b map[string]string) string {
	if v, ok := b[t]; ok {
		return v
	}
	if len(t) > 2 && t[:2] == "[]" {
		return "[]" + templateASTType(t[2:], b)
	}
	if len(t) > 4 && t[:4] == "map[" {
		if n := sourceMapClose(t); n > 0 {
			return "map[" + templateASTType(t[4:n], b) + "]" + templateASTType(t[n+1:], b)
		}
	}
	return t
}
func cloneTemplateExprs(xs []Expr, b map[string]string) []Expr {
	out := make([]Expr, len(xs))
	for i, x := range xs {
		out[i] = cloneTemplateExpr(x, b)
	}
	return out
}
func cloneTemplateExpr(e Expr, b map[string]string) Expr {
	switch x := e.(type) {
	case nil, Lit:
		return e
	case Name:
		if x.S == templateASTSelf || strings.HasPrefix(x.S, templateASTDependency) {
			x.S = b[x.S]
		}
		x.Binding = new(int)
		return x
	case Unary:
		x.X = cloneTemplateExpr(x.X, b)
		return x
	case Binary:
		x.L = cloneTemplateExpr(x.L, b)
		x.R = cloneTemplateExpr(x.R, b)
		return x
	case Call:
		x.F = cloneTemplateExpr(x.F, b)
		x.Args = cloneTemplateExprs(x.Args, b)
		x.Resolved = new(Expr)
		return x
	case Index:
		x.X = cloneTemplateExpr(x.X, b)
		x.I = cloneTemplateExpr(x.I, b)
		x.WidenKey = new(bool)
		return x
	case Field:
		x.X = cloneTemplateExpr(x.X, b)
		return x
	case Array:
		x.Type = templateASTType(x.Type, b)
		x.Items = cloneTemplateExprs(x.Items, b)
		return x
	case MapLit:
		x.Keys = cloneTemplateExprs(x.Keys, b)
		x.Vals = cloneTemplateExprs(x.Vals, b)
		return x
	case StructLit:
		x.Type = templateASTType(x.Type, b)
		m := map[string]Expr{}
		for k, v := range x.Fields {
			m[k] = cloneTemplateExpr(v, b)
		}
		x.Fields = m
		return x
	}
	panic("unsupported template AST expression")
}
func cloneTemplateStmts(ss []Stmt, b map[string]string) []Stmt {
	out := make([]Stmt, len(ss))
	for i, s := range ss {
		out[i] = cloneTemplateStmt(s, b)
	}
	return out
}
func cloneTemplateStmt(s Stmt, b map[string]string) Stmt {
	switch x := s.(type) {
	case nil, Flow:
		return s
	case VarDecl:
		x.Binding = new(int)
		x.Type = templateASTType(x.Type, b)
		x.Value = cloneTemplateExpr(x.Value, b)
		return x
	case Assign:
		x.Target = cloneTemplateExpr(x.Target, b)
		x.Value = cloneTemplateExpr(x.Value, b)
		return x
	case ExprStmt:
		x.X = cloneTemplateExpr(x.X, b)
		return x
	case If:
		x.Cond = cloneTemplateExpr(x.Cond, b)
		x.Then = cloneTemplateStmts(x.Then, b)
		x.Else = cloneTemplateStmts(x.Else, b)
		return x
	case While:
		x.Cond = cloneTemplateExpr(x.Cond, b)
		x.Body = cloneTemplateStmts(x.Body, b)
		return x
	case For:
		x.Init = cloneTemplateStmt(x.Init, b)
		x.Post = cloneTemplateStmt(x.Post, b)
		x.Cond = cloneTemplateExpr(x.Cond, b)
		x.Body = cloneTemplateStmts(x.Body, b)
		return x
	case Return:
		x.X = cloneTemplateExpr(x.X, b)
		return x
	case Throw:
		x.Value = cloneTemplateExpr(x.Value, b)
		return x
	case MatchStmt:
		x.Value = cloneTemplateExpr(x.Value, b)
		x.Arms = append([]MatchArm(nil), x.Arms...)
		for i := range x.Arms {
			x.Arms[i].Type = templateASTType(x.Arms[i].Type, b)
			x.Arms[i].Names = append([]string(nil), x.Arms[i].Names...)
			x.Arms[i].Body = cloneTemplateStmts(x.Arms[i].Body, b)
		}
		return x
	case TryCatch:
		x.Binding = new(int)
		x.Body = cloneTemplateStmts(x.Body, b)
		x.Handler = cloneTemplateStmts(x.Handler, b)
		return x
	case StructDecl, ClassDecl:
		if b == nil {
			// Trait composition leaves nested declarations opaque, as the
			// statement checker does. Only executable bodies need cloning.
			return s
		}
	}
	panic("unsupported template AST statement")
}

// Parse nominal declaration trees that do not require the dependent-type
// worklist. Field/variant labels remain value names, never type substitutions.
func parseTemplateAggregate(body []Token, params []string) Stmt {
	if len(body) < 3 || (body[0].Kind != "struct" && body[0].Kind != "enum" && body[0].Kind != "class" && body[0].Kind != "interface") {
		return nil
	}
	// Reuse the syntax gate for type positions; dependent applications still
	// use the legacy path until generic type nodes can represent them.
	body = templateSelfReferences(body, params)
	if !templateASTCandidate(body) {
		return nil
	}
	for _, p := range params {
		if p == "int64" || p == "float" || p == "map" {
			return nil
		}
	}
	p := Parser{ts: append(append([]Token{}, body...), Token{"EOF", "", body[0].Pos})}
	d, err := p.statement()
	if err != nil || !p.check("EOF") {
		return nil
	}
	switch d.(type) {
	case StructDecl, EnumDecl, ClassDecl:
		return d
	}
	return nil
}
func (c *templateContext) specializeAggregate(d sourceTemplate, name string, args [][]Token, extra ...map[string]string) (Stmt, bool) {
	if d.aggregate == nil {
		return nil, false
	}
	bindings := map[string]string{templateASTSelf: name}
	for _, x := range extra {
		for k, v := range x {
			bindings[k] = v
		}
	}
	for i, a := range args {
		t, ok := c.canonicalTemplateType(a, d.body[0].Pos)
		if !ok {
			return nil, false
		}
		bindings[d.params[i]] = t
	}
	cloneParams := func(ps []Param) []Param {
		out := append([]Param(nil), ps...)
		for i := range out {
			out[i].Type = templateASTType(out[i].Type, bindings)
		}
		return out
	}
	switch a := d.aggregate.(type) {
	case ClassDecl:
		for _, call := range d.calls {
			if _, ok := c.defs[call]; ok {
				return nil, false
			}
			if _, ok := bindings[call]; ok {
				return nil, false
			}
		}
		bindings[a.Name] = name
		a.Name = name
		a.Fields = append([]ClassField(nil), a.Fields...)
		for i := range a.Fields {
			a.Fields[i].Type = templateASTType(a.Fields[i].Type, bindings)
		}
		a.Methods = append([]ClassMethod(nil), a.Methods...)
		for i := range a.Methods {
			f := &a.Methods[i].Fn
			f.Params = cloneParams(f.Params)
			for j := range f.Params {
				f.Params[j].Binding = new(int)
				f.Params[j].Default = cloneTemplateExpr(f.Params[j].Default, bindings)
			}
			f.Ret = templateASTType(f.Ret, bindings)
			f.Body = cloneTemplateStmts(f.Body, bindings)
		}
		return a, true
	case StructDecl:
		a.Name = name
		a.Fields = cloneParams(a.Fields)
		return a, true
	case EnumDecl:
		a.Name = name
		a.Variants = append([]EnumVariant(nil), a.Variants...)
		for i := range a.Variants {
			a.Variants[i].Params = cloneParams(a.Variants[i].Params)
		}
		return a, true
	}
	return nil, false
}
