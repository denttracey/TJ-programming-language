package tj

import (
	"fmt"
	"strings"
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
	case "int", "int64", "float", "float64", "bool", "string", "bytes", "bytearray", "any", "void", "function", "null", "Task", "Error":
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
		if p.check("else") {
			return nil, diag(p.peek().Pos, "default match arms are unsupported; name an enum variant")
		}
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
				if p.check("(") {
					return nil, diag(p.peek().Pos, "nested match patterns are unsupported")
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
func (l *enumLower) prepare(p *Program) error {
	l.enums = map[string]EnumDecl{}
	other := map[string]bool{}
	for _, s := range p.Stmts {
		switch x := s.(type) {
		case EnumDecl:
			if _, ok := l.enums[x.Name]; ok {
				if isGenericInstance(x.Name) {
					continue
				}
				return diag(x.At(), "duplicate enum %s", x.Name)
			}
			l.enums[x.Name] = x
			l.order = append(l.order, x)
		case StructDecl:
			other[x.Name] = true
		case ClassDecl:
			other[x.Name] = true
		case FnDecl:
			other[x.Name] = true
		}
	}
	for _, d := range l.order {
		if other[d.Name] {
			return diag(d.At(), "enum name conflicts with declaration %s", d.Name)
		}
	}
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
			v, e := l.stmt(s)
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
		// Constructors can be rewritten now. Arm resolution waits for the checker.
		x.Value = l.expr(x.Value)
		for i := range x.Arms {
			x.Arms[i].Body, e = l.body(x.Arms[i].Body)
			if e != nil {
				return nil, e
			}
		}
		return x, nil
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

// The checker supplies the lexical scrutinee type after signatures and
// bindings are known. Lowering consumes that exact enum and its variants.
func (c *checker) checkMatch(m MatchStmt) (Stmt, error) {
	typ, err := c.expr(m.Value)
	if err != nil {
		return nil, err
	}
	d, err := c.resolveMatch(m, typ)
	if err != nil {
		return nil, err
	}
	lowered, subject := c.enums.match(m, d)
	// The subject was already checked in the enclosing scope. Bind its
	// inferred type in the generated scope and check the rest of the body.
	c.push()
	defer c.pop()
	if err := c.declare(subject.Name, typ, subject.At(), false); err != nil {
		return nil, err
	}
	recordSymbol(subject.Binding, c.nextSymbol)
	if err := c.stmts(lowered.Then[1:]); err != nil {
		return nil, err
	}
	return lowered, nil
}

func matchTypeName(typ string) string {
	_, owner, args := sourceInstance(typ)
	if owner == "" {
		return typ
	}
	for i, arg := range args {
		args[i] = matchTypeName(arg)
	}
	return owner + "[" + strings.Join(args, ", ") + "]"
}

func (c *checker) findMatchEnum(typ string) (EnumDecl, bool) {
	if d, ok := c.enums.enums[typ]; ok {
		return d, true
	}
	id := c.types.intern(typ)
	d, ok := c.enums.enums[c.types.spelling(id)]
	return d, ok
}

func (c *checker) resolveMatch(m MatchStmt, typ string) (EnumDecl, error) {
	var d EnumDecl
	if typ != "any" {
		var ok bool
		if d, ok = c.findMatchEnum(typ); !ok {
			return d, diag(m.At(), "match scrutinee must be an enum, got %s", matchTypeName(typ))
		}
	}
	seen := map[string]bool{}
	for _, a := range m.Arms {
		if a.Type == "" && a.Variant == "_" {
			return d, diag(a.Pos, "wildcard match arms are unsupported; name an enum variant")
		}
		if a.Type != "" {
			qualified, ok := c.findMatchEnum(a.Type)
			if !ok {
				return d, diag(a.Pos, "unknown enum qualifier %s", matchTypeName(a.Type))
			}
			if d.Name != "" && c.types.intern(qualified.Name) != c.types.intern(d.Name) {
				if typ == "any" {
					return d, diag(a.Pos, "conflicting match enum qualifiers %s and %s", matchTypeName(d.Name), matchTypeName(qualified.Name))
				}
				return d, diag(a.Pos, "qualified match pattern names %s, but scrutinee has enum type %s", matchTypeName(qualified.Name), matchTypeName(d.Name))
			}
			d = qualified
		}
		if seen[a.Variant] {
			return d, diag(a.Pos, "duplicate match variant %s", a.Variant)
		}
		seen[a.Variant] = true
	}
	if d.Name == "" {
		var err error
		if d, err = c.enums.resolveDynamicMatch(m); err != nil {
			return d, err
		}
	}
	for _, a := range m.Arms {
		_, v, ok := d.find(a.Variant)
		if !ok {
			return d, diag(a.Pos, "unknown match variant %s for enum %s", a.Variant, matchTypeName(d.Name))
		}
		if len(a.Names) != len(v.Params) {
			return d, diag(a.Pos, "wrong payload arity for %s: expected %d, got %d", a.Variant, len(v.Params), len(a.Names))
		}
	}
	if len(seen) != len(d.Variants) {
		return d, diag(m.At(), "non-exhaustive match for %s", matchTypeName(d.Name))
	}
	return d, nil
}

func (l *enumLower) resolveDynamicMatch(m MatchStmt) (EnumDecl, error) {
	var selected EnumDecl
	for _, d := range l.order {
		valid := true
		for _, a := range m.Arms {
			if _, _, ok := d.find(a.Variant); !ok {
				valid = false
				break
			}
		}
		if valid {
			if selected.Name != "" {
				return selected, diag(m.At(), "ambiguous match on any: multiple enums match the variants; qualify an arm")
			}
			selected = d
		}
	}
	if selected.Name != "" {
		return selected, nil
	}
	for _, a := range m.Arms {
		found := false
		for _, d := range l.order {
			if _, _, ok := d.find(a.Variant); ok {
				found = true
				break
			}
		}
		if !found {
			return selected, diag(a.Pos, "unknown match variant %s: no enum declares it for this any scrutinee", a.Variant)
		}
	}
	return selected, diag(m.At(), "no enum matches all variants of match on any")
}

func (l *enumLower) match(m MatchStmt, d EnumDecl) (If, VarDecl) {
	b := m.base
	l.next++
	tmp := fmt.Sprintf("__tj_local_enum_match_%d", l.next)
	subject := Name{b, tmp, new(int)}
	// Preserve the subject type in the temporary. The cast checks dynamic
	// subjects before any tag or payload field read.
	decl := VarDecl{b, tmp, "", m.Value, false, new(int)}
	guard := Call{b, Name{b, "asType", new(int)}, []Expr{subject, Lit{b, d.Name}}, nil}
	checked := Name{b, tmp + "_checked", new(int)}
	stmts := []Stmt{decl, VarDecl{b, checked.S, d.Name, guard, false, new(int)}}
	other := []Stmt{throwCheckedError(b, "InvalidEnum", "invalid enum tag")}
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
		body = append(body, a.Body...)
		other = []Stmt{If{b, Binary{b, "==", Field{b, checked, enumTag}, Lit{b, int64(tag)}}, body, other}}
	}
	return If{b, Lit{b, true}, append(stmts, other...), nil}, decl
}
