package tj

import (
	"fmt"
)

// Enums are closed nominal sums. Before checking the ordinary AST, generate
// inaccessible tag/payload fields and typed variant constructors. Each arm
// receives its own lexical scope. No unchecked payload indexing is emitted.
type EnumVariant struct {
	Name   string
	Params []Param
}
type EnumDecl struct {
	base
	Name     string
	Variants []EnumVariant
}

func (EnumDecl) stmt() {}

type MatchArm struct {
	Type, Variant string
	Names         []string
	Body          []Stmt
	Pos           Pos
}
type MatchStmt struct {
	base
	Value Expr
	Arms  []MatchArm
}

func (MatchStmt) stmt() {}

const enumTag = "__tj_local_enum_tag"
const enumPayload = "__tj_local_enum_payload"

func enumVariantName(typ, variant, suffix string) string {
	return fmt.Sprintf("__tj_local_enum_%d_%s_%s_%s", len(typ), typ, variant, suffix)
}
func (p *Parser) enumDecl(pos Pos) (Stmt, error) {
	name, e := p.need("IDENT", "expected enum name")
	if e != nil {
		return nil, e
	}
	switch name.Text {
	case "int", "int64", "float", "float64", "bool", "string", "bytes", "bytearray", "any", "void", "function", "null":
		return nil, diag(name.Pos, "enum name conflicts with built-in type %s", name.Text)
	}
	for _, k := range []string{":", "NEWLINE", "INDENT"} {
		if _, e = p.need(k, "expected enum block"); e != nil {
			return nil, e
		}
	}
	d := EnumDecl{base: base{pos}, Name: name.Text}
	seen := map[string]bool{}
	for !p.check("DEDENT") && !p.check("EOF") {
		v, e := p.need("IDENT", "expected enum variant")
		if e != nil {
			return nil, e
		}
		if seen[v.Text] {
			return nil, diag(v.Pos, "duplicate enum variant %s", v.Text)
		}
		seen[v.Text] = true
		variant := EnumVariant{Name: v.Text}
		names := map[string]bool{}
		if p.match("(") {
			for !p.check(")") {
				n, e := p.need("IDENT", "expected payload field")
				if e != nil {
					return nil, e
				}
				if names[n.Text] {
					return nil, diag(n.Pos, "duplicate enum payload field")
				}
				names[n.Text] = true
				if _, e = p.need(":", "expected payload type"); e != nil {
					return nil, e
				}
				t, e := p.typeName()
				if e != nil {
					return nil, e
				}
				if t == "void" {
					return nil, diag(n.Pos, "enum payload cannot be void")
				}
				variant.Params = append(variant.Params, Param{Name: n.Text, Type: t, Binding: new(int)})
				if !p.match(",") {
					break
				}
			}
			if _, e = p.need(")", "expected end of payload"); e != nil {
				return nil, e
			}
		}
		if _, e = p.need("NEWLINE", "expected end of enum variant"); e != nil {
			return nil, e
		}
		d.Variants = append(d.Variants, variant)
	}
	if _, e = p.need("DEDENT", "expected end of enum"); e != nil {
		return nil, e
	}
	if len(d.Variants) == 0 {
		return nil, diag(pos, "empty enum")
	}
	return d, nil
}
func (p *Parser) matchStatement(pos Pos) (Stmt, error) {
	value, e := p.expression(0)
	if e != nil {
		return nil, e
	}
	for _, k := range []string{":", "NEWLINE", "INDENT"} {
		if _, e = p.need(k, "expected match block"); e != nil {
			return nil, e
		}
	}
	m := MatchStmt{base: base{pos}, Value: value}
	for !p.check("DEDENT") && !p.check("EOF") {
		v, e := p.need("IDENT", "expected variant pattern")
		if e != nil {
			return nil, e
		}
		name, e := p.sumName(v)
		if e != nil {
			return nil, e
		}
		a := MatchArm{Variant: name, Pos: v.Pos}
		if p.match(".") {
			a.Type = name
			v, e = p.need("IDENT", "expected qualified variant")
			if e != nil {
				return nil, e
			}
			a.Variant = v.Text
		}
		if p.match("(") {
			seen := map[string]bool{}
			for !p.check(")") {
				n, e := p.need("IDENT", "expected payload binding")
				if e != nil {
					return nil, e
				}
				if seen[n.Text] {
					return nil, diag(n.Pos, "duplicate match binding")
				}
				seen[n.Text] = true
				a.Names = append(a.Names, n.Text)
				if !p.match(",") {
					break
				}
			}
			if _, e = p.need(")", "expected end of pattern"); e != nil {
				return nil, e
			}
		}
		a.Body, e = p.block()
		if e != nil {
			return nil, e
		}
		m.Arms = append(m.Arms, a)
	}
	if _, e = p.need("DEDENT", "expected end of match"); e != nil {
		return nil, e
	}
	if len(m.Arms) == 0 {
		return nil, diag(pos, "empty match")
	}
	return m, nil
}
func (d EnumDecl) find(name string) (int, EnumVariant, bool) {
	for i, v := range d.Variants {
		if v.Name == name {
			return i, v, true
		}
	}
	return 0, EnumVariant{}, false
}
func lowerEnums(p *Program) error {
	enums := map[string]EnumDecl{}
	var order []EnumDecl
	other := map[string]bool{}
	for _, s := range p.Stmts {
		switch x := s.(type) {
		case EnumDecl:
			if _, ok := enums[x.Name]; ok {
				if isGenericInstance(x.Name) {
					continue
				}
				return diag(x.At(), "duplicate enum %s", x.Name)
			}
			enums[x.Name] = x
			order = append(order, x)
		case StructDecl:
			other[x.Name] = true
		case ClassDecl:
			other[x.Name] = true
		case FnDecl:
			other[x.Name] = true
		}
	}
	// Even without enum declarations, reject a match rather than letting it fall through.
	for _, d := range order {
		if other[d.Name] {
			return diag(d.At(), "enum name conflicts with declaration %s", d.Name)
		}
	}
	lower := enumLower{enums: enums, order: order}
	var roots []Stmt
	generated := map[string]bool{}
	for _, s := range p.Stmts {
		if d, ok := s.(EnumDecl); ok {
			if generated[d.Name] && isGenericInstance(d.Name) {
				continue
			}
			generated[d.Name] = true
			roots = append(roots, enumDeclarations(d)...)
		} else {
			v, e := lower.stmt(s)
			if e != nil {
				return e
			}
			roots = append(roots, v)
		}
	}
	p.Stmts = roots
	return nil
}
func enumDeclarations(d EnumDecl) []Stmt {
	b := d.base
	roots := []Stmt{StructDecl{b, d.Name, []Param{{Name: enumTag, Type: "int", Binding: new(int)}, {Name: enumPayload, Type: "any", Binding: new(int)}}}}
	for i, v := range d.Variants {
		var payload Expr = Lit{b, false}
		if len(v.Params) > 0 {
			typ := enumVariantName(d.Name, v.Name, "payload")
			roots = append(roots, StructDecl{b, typ, v.Params})
			fields := map[string]Expr{}
			for _, p := range v.Params {
				fields[p.Name] = Name{b, p.Name, new(int)}
			}
			payload = StructLit{b, typ, fields}
		}
		value := StructLit{b, d.Name, map[string]Expr{enumTag: Lit{b, int64(i)}, enumPayload: payload}}
		// Specialized enum variants may share template parameter records.
		// Each generated constructor owns its own lexical parameter IDs.
		params := append([]Param(nil), v.Params...)
		for i := range params {
			params[i].Binding = new(int)
		}
		roots = append(roots, FnDecl{b, enumVariantName(d.Name, v.Name, "make"), params, d.Name, []Stmt{Return{b, value}}})
	}
	return roots
}

type enumLower struct {
	enums map[string]EnumDecl
	order []EnumDecl
	next  int
}

func (l *enumLower) expr(e Expr) Expr {
	if e == nil {
		return nil
	}
	constructor := func(f Field) (Name, bool) {
		if n, ok := f.X.(Name); ok {
			if d, ok := l.enums[n.S]; ok {
				if _, _, ok := d.find(f.N); ok {
					return Name{f.base, enumVariantName(d.Name, f.N, "make"), new(int)}, true
				}
			}
		}
		return Name{}, false
	}
	switch x := e.(type) {
	case Call:
		if f, ok := x.F.(Field); ok {
			if n, yes := constructor(f); yes {
				x.F = n
			} else {
				x.F = l.expr(x.F)
			}
		} else {
			x.F = l.expr(x.F)
		}
		for i := range x.Args {
			x.Args[i] = l.expr(x.Args[i])
		}
		return x
	case Field:
		if n, ok := constructor(x); ok {
			return Call{x.base, n, nil, nil}
		}
		x.X = l.expr(x.X)
		return x
	case Unary:
		x.X = l.expr(x.X)
		return x
	case Binary:
		x.L = l.expr(x.L)
		x.R = l.expr(x.R)
		return x
	case Index:
		x.X = l.expr(x.X)
		x.I = l.expr(x.I)
		return x
	case Array:
		for i := range x.Items {
			x.Items[i] = l.expr(x.Items[i])
		}
		return x
	case MapLit:
		for i := range x.Keys {
			x.Keys[i] = l.expr(x.Keys[i])
			x.Vals[i] = l.expr(x.Vals[i])
		}
		return x
	case StructLit:
		for k, v := range x.Fields {
			x.Fields[k] = l.expr(v)
		}
		return x
	}
	return e
}
func (l *enumLower) body(ss []Stmt) ([]Stmt, error) {
	for i, s := range ss {
		v, e := l.stmt(s)
		if e != nil {
			return nil, e
		}
		ss[i] = v
	}
	return ss, nil
}
func (l *enumLower) stmt(s Stmt) (Stmt, error) {
	var e error
	switch x := s.(type) {
	case EnumDecl:
		return nil, diag(x.At(), "enum declarations must be at module scope")
	case MatchStmt:
		return l.match(x)
	case FnDecl:
		x.Body, e = l.body(x.Body)
		return x, e
	case ClassDecl:
		for i := range x.Methods {
			x.Methods[i].Fn.Body, e = l.body(x.Methods[i].Fn.Body)
			if e != nil {
				return nil, e
			}
		}
		return x, nil
	case VarDecl:
		x.Value = l.expr(x.Value)
		return x, nil
	case Assign:
		x.Target = l.expr(x.Target)
		x.Value = l.expr(x.Value)
		return x, nil
	case ExprStmt:
		x.X = l.expr(x.X)
		return x, nil
	case Return:
		x.X = l.expr(x.X)
		return x, nil
	case Throw:
		x.Value = l.expr(x.Value)
		return x, nil
	case If:
		x.Cond = l.expr(x.Cond)
		x.Then, e = l.body(x.Then)
		if e == nil {
			x.Else, e = l.body(x.Else)
		}
		return x, e
	case While:
		x.Cond = l.expr(x.Cond)
		x.Body, e = l.body(x.Body)
		return x, e
	case For:
		x.Init, e = l.stmt(x.Init)
		if e != nil {
			return nil, e
		}
		x.Post, e = l.stmt(x.Post)
		if e != nil {
			return nil, e
		}
		x.Cond = l.expr(x.Cond)
		x.Body, e = l.body(x.Body)
		return x, e
	case TryCatch:
		x.Body, e = l.body(x.Body)
		if e == nil {
			x.Handler, e = l.body(x.Handler)
		}
		return x, e
	}
	return s, nil
}
func (l *enumLower) match(m MatchStmt) (Stmt, error) {
	b := m.base
	var candidates []EnumDecl
	for _, d := range l.order {
		valid := true
		for _, a := range m.Arms {
			if a.Type != "" && a.Type != d.Name {
				valid = false
			}
			if _, _, ok := d.find(a.Variant); !ok {
				valid = false
			}
		}
		if valid {
			candidates = append(candidates, d)
		}
	}
	if len(candidates) != 1 {
		return nil, diag(m.At(), "match variants must identify exactly one enum; use qualified patterns")
	}
	d := candidates[0]
	seen := map[string]bool{}
	for _, a := range m.Arms {
		_, v, _ := d.find(a.Variant)
		if seen[a.Variant] {
			return nil, diag(a.Pos, "duplicate match variant %s", a.Variant)
		}
		seen[a.Variant] = true
		if len(a.Names) != len(v.Params) {
			return nil, diag(a.Pos, "wrong payload arity for %s", a.Variant)
		}
	}
	if len(seen) != len(d.Variants) {
		return nil, diag(m.At(), "non-exhaustive match for %s", d.Name)
	}
	l.next++
	tmp := fmt.Sprintf("__tj_local_enum_match_%d", l.next)
	subject := Name{b, tmp, new(int)}
	// The typed declaration rejects a mismatched nominal type; the cast protects
	// dynamic any values before the first field read.
	decl := VarDecl{b, tmp, d.Name, l.expr(m.Value), false, new(int)}
	guard := Call{b, Name{b, "asType", new(int)}, []Expr{subject, Lit{b, d.Name}}, nil}
	checked := Name{b, tmp + "_checked", new(int)}
	stmts := []Stmt{decl, VarDecl{b, checked.S, d.Name, guard, false, new(int)}}
	other := []Stmt{Throw{b, Lit{b, "invalid enum tag"}}}
	for i := len(m.Arms) - 1; i >= 0; i-- {
		a := m.Arms[i]
		tag, v, _ := d.find(a.Variant)
		var body []Stmt
		if len(v.Params) > 0 {
			pt := enumVariantName(d.Name, v.Name, "payload")
			pn := Name{b, tmp + "_payload", new(int)}
			cast := Call{b, Name{b, "asType", new(int)}, []Expr{Field{b, checked, enumPayload}, Lit{b, pt}}, nil}
			body = append(body, VarDecl{b, pn.S, pt, cast, false, new(int)})
			for j, n := range a.Names {
				body = append(body, VarDecl{b, n, v.Params[j].Type, Field{b, pn, v.Params[j].Name}, false, new(int)})
			}
		}
		tail, e := l.body(a.Body)
		if e != nil {
			return nil, e
		}
		body = append(body, tail...)
		other = []Stmt{If{b, Binary{b, "==", Field{b, checked, enumTag}, Lit{b, int64(tag)}}, body, other}}
	}
	return If{b, Lit{b, true}, append(stmts, other...), nil}, nil
}
