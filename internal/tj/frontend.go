package tj

import (
	"fmt"
	"strconv"
	"strings"
)

type Pos struct{ Line, Col int }
type Token struct {
	Kind, Text string
	Pos        Pos
}

// Lex performs indentation-aware tokenization. Tabs advance to the next four-column stop.
func Lex(src string) ([]Token, error) {
	if strings.ContainsRune(src, 0) {
		return nil, diag(Pos{1, 1}, "TJ source cannot contain NUL")
	}
	var out []Token
	indents := []int{0}
	var braceOpeners []Pos
	lines := strings.Split(strings.ReplaceAll(src, "\r\n", "\n"), "\n")
	emit := func(k, s string, l, c int) { out = append(out, Token{k, s, Pos{l, c}}) }
	for li, line := range lines {
		n := 0
		for n < len(line) && (line[n] == ' ' || line[n] == '\t') {
			if line[n] == '\t' {
				n = ((n / 4) + 1) * 4
			} else {
				n++
			}
		}
		body := line
		if n > 0 { // count visual indentation independently of byte count
			j := 0
			visual := 0
			for j < len(line) && (line[j] == ' ' || line[j] == '\t') {
				if line[j] == '\t' {
					visual = ((visual / 4) + 1) * 4
				} else {
					visual++
				}
				j++
			}
			body = line[j:]
			n = visual
		}
		trimmed := strings.TrimSpace(body)
		if trimmed == "" || strings.HasPrefix(trimmed, "#") {
			continue
		}
		lineNo := li + 1
		// A continuation line leaves the enclosing block indentation alone.
		if len(braceOpeners) == 0 {
			if n > indents[len(indents)-1] {
				if n-indents[len(indents)-1] != 4 {
					return nil, diag(Pos{lineNo, 1}, "indentation increased by %d columns; expected one level (4 columns)", n-indents[len(indents)-1])
				}
				indents = append(indents, n)
				emit("INDENT", "", lineNo, 1)
			} else if n < indents[len(indents)-1] {
				for n < indents[len(indents)-1] {
					indents = indents[:len(indents)-1]
					emit("DEDENT", "", lineNo, 1)
				}
				if n != indents[len(indents)-1] {
					return nil, diag(Pos{lineNo, 1}, "indentation does not match an earlier block")
				}
			}
		}
		for i := 0; i < len(body); {
			c := body[i]
			col := i + 1
			if c == ' ' || c == '\t' {
				i++
				continue
			}
			if c == '#' {
				break
			}
			interp := c == 'f' && i+1 < len(body) && body[i+1] == '"'
			if interp || c == '"' || c == '\'' || c == '`' {
				if interp {
					i++
					c = body[i]
				}
				q := c
				start := i
				i++
				esc := false
				closed := false
				for i < len(body) {
					x := body[i]
					i++
					if q != '`' && esc && x != 'n' && x != 'r' && x != 't' && x != '0' && x != '\\' && x != q {
						return nil, diag(Pos{lineNo, col}, "unsupported string escape; use bytes for binary text")
					}
					if q != '`' && x == '\\' && !esc {
						esc = true
						continue
					}
					if x == q && !esc {
						closed = true
						break
					}
					esc = false
				}
				if !closed {
					return nil, diag(Pos{lineNo, col}, "unterminated string literal")
				}
				if interp {
					emit("FSTRING", body[start:i], lineNo, col)
				} else {
					emit("STRING", body[start:i], lineNo, col)
				}
				continue
			}
			if asciiIdentLetter(c) || c == '_' {
				st := i
				i++
				for i < len(body) && (asciiIdentLetter(body[i]) || (body[i] >= '0' && body[i] <= '9') || body[i] == '_') {
					i++
				}
				word := body[st:i]
				if reservedLocalName(word) {
					return nil, diag(Pos{lineNo, col}, "reserved compiler identifier")
				}
				kind := "IDENT"
				switch word {
				case "enum", "match", "fn", "struct", "class", "extends", "interface", "trait", "implements", "with", "static", "public", "private", "protected", "self", "import", "let", "var", "if", "else", "elif", "while", "for", "return", "break", "continue", "true", "false", "try", "catch", "throw":
					kind = word
				}
				emit(kind, word, lineNo, col)
				continue
			}
			if c >= '0' && c <= '9' {
				st := i
				i++
				for i < len(body) && ((body[i] >= '0' && body[i] <= '9') || body[i] == '.' && !(i+1 < len(body) && body[i+1] == '.') || body[i] == 'e' || body[i] == 'E' || body[i] == '+' && i > st && (body[i-1] == 'e' || body[i-1] == 'E') || body[i] == '-' && i > st && (body[i-1] == 'e' || body[i-1] == 'E')) {
					i++
				}
				emit("NUMBER", body[st:i], lineNo, col)
				continue
			}
			matched := ""
			for _, op := range []string{"<<=", ">>=", "<<", ">>", "&=", "|=", "^=", "..", "->", "==", "!=", "<=", ">=", "+=", "-=", "*=", "/=", "%=", "++", "--", ":=", "&&", "||"} {
				if strings.HasPrefix(body[i:], op) {
					matched = op
					break
				}
			}
			if matched != "" {
				emit(matched, matched, lineNo, col)
				i += len(matched)
				continue
			}
			if strings.ContainsRune("()[]{}:,.+-*/%<>=!;?&|^~", rune(c)) {
				switch c {
				case '{':
					braceOpeners = append(braceOpeners, Pos{lineNo, len(line) - len(body) + col})
				case '}':
					if len(braceOpeners) == 0 {
						return nil, diag(Pos{lineNo, len(line) - len(body) + col}, "unmatched '}'")
					}
					braceOpeners = braceOpeners[:len(braceOpeners)-1]
				}
				emit(string(c), string(c), lineNo, col)
				i++
				continue
			}
			return nil, diag(Pos{lineNo, col}, "unexpected character %q", c)
		}
		if len(braceOpeners) == 0 {
			emit("NEWLINE", "", lineNo, len(body)+1)
		}
	}
	if len(braceOpeners) != 0 {
		return nil, diag(braceOpeners[len(braceOpeners)-1], "unclosed '{'")
	}
	for len(indents) > 1 {
		indents = indents[:len(indents)-1]
		emit("DEDENT", "", len(lines), 1)
	}
	emit("EOF", "", len(lines), 1)
	return out, nil
}
func diag(p Pos, f string, a ...any) error {
	return fmt.Errorf("TJ:%d:%d: %s", p.Line, p.Col, fmt.Sprintf(f, a...))
}

type Expr interface {
	expr()
	At() Pos
}
type Stmt interface {
	stmt()
	At() Pos
}
type base struct{ P Pos }

func (b base) At() Pos { return b.P }

type Lit struct {
	base
	V any
}

func (Lit) expr() {}

type Name struct {
	base
	S       string
	Binding *int
}

func (Name) expr() {}

type Unary struct {
	base
	Op string
	X  Expr
}

func (Unary) expr() {}

type Binary struct {
	base
	Op   string
	L, R Expr
}

func (Binary) expr() {}

type Call struct {
	base
	F        Expr
	Args     []Expr
	Resolved *Expr
}

func (Call) expr() {}

type Index struct {
	base
	X, I     Expr
	WidenKey *bool // checker-selected integer-to-float map key conversion
}

func (Index) expr() {}

type Field struct {
	base
	X Expr
	N string
}

func (Field) expr() {}

type Array struct {
	base
	Items []Expr
	Type  string
}

func (Array) expr() {}

type MapLit struct {
	base
	Keys, Vals []Expr
}

func (MapLit) expr() {}

type StructLit struct {
	base
	Type   string
	Fields map[string]Expr
}

func (StructLit) expr() {}

type FnDecl struct {
	base
	Name   string
	Params []Param
	Ret    string
	Body   []Stmt
}

func (FnDecl) stmt() {}

type Param struct {
	Name, Type string
	Default    Expr
	Binding    *int
}
type StructDecl struct {
	base
	Name   string
	Fields []Param
}

func (StructDecl) stmt() {}

type ClassField struct{ Name, Type, Visibility string }
type ClassMethod struct {
	Fn         FnDecl
	Visibility string
	Static     bool
}
type ClassDecl struct {
	base
	Name, Parent       string
	Flavor             string // class, interface, trait
	Interfaces, Traits []string
	Fields             []ClassField
	Methods            []ClassMethod
}

func (ClassDecl) stmt() {}

type VarDecl struct {
	base
	Name, Type string
	Value      Expr
	Mutable    bool
	Binding    *int
}

func (VarDecl) stmt() {}

type Assign struct {
	base
	Target Expr
	Op     string
	Value  Expr
}

func (Assign) stmt() {}

type ExprStmt struct {
	base
	X Expr
}

func (ExprStmt) stmt() {}

type If struct {
	base
	Cond       Expr
	Then, Else []Stmt
}

func (If) stmt() {}

type While struct {
	base
	Cond Expr
	Body []Stmt
}

func (While) stmt() {}

type For struct {
	base
	Init Stmt
	Cond Expr
	Post Stmt
	Body []Stmt
}

func (For) stmt() {}

type Return struct {
	base
	X Expr
}

func (Return) stmt() {}

type Flow struct {
	base
	Kind string
}

func (Flow) stmt() {}

type Throw struct {
	base
	Value Expr
}

func (Throw) stmt() {}

type TryCatch struct {
	base
	Body    []Stmt
	Name    string
	Handler []Stmt
	Binding *int
}

func (TryCatch) stmt() {}

type Program struct {
	Stmts          []Stmt
	Imports        []string
	templateShapes map[string]sourceInstanceDescriptor
	checkedTypes   *sourceTypePool
}

type Parser struct {
	ts                 []Token
	i                  int
	returnType         string
	propagationReturns map[string]string
	sums               sumDeclarations
}

func Parse(ts []Token) (*Program, error) {
	ctx := newTemplateContext()
	p, e := parseWithTemplates(ts, ctx)
	if e != nil {
		return nil, e
	}
	if e = ctx.attachGenericMethods(p); e != nil {
		return nil, e
	}
	return p, nil
}
func parseWithTemplates(ts []Token, ctx *templateContext) (*Program, error) {
	ctx.astPending = nil
	ts, err := ctx.expand(ts)
	if err != nil {
		return nil, err
	}
	p := &Parser{ts: ts}
	pr := &Program{}
	for p.peek().Kind != "EOF" {
		if p.match("NEWLINE") {
			continue
		}
		if p.match("import") {
			tok, e := p.need("STRING", "import expects a quoted module name")
			if e != nil {
				return nil, e
			}
			name, e := strconv.Unquote(tok.Text)
			if e != nil {
				return nil, diag(tok.Pos, "invalid module path: %v", e)
			}
			pr.Imports = append(pr.Imports, name)
			if _, e := p.need("NEWLINE", "expected end of import"); e != nil {
				return nil, e
			}
			continue
		}
		s, e := p.statement()
		if e != nil {
			return nil, e
		}
		pr.Stmts = appendParsedStatement(pr.Stmts, s)
	}
	for _, d := range p.sums.enums {
		registerSumShape(ctx, d)
		pr.Stmts = append(pr.Stmts, d)
	}
	pr.Stmts = append(pr.Stmts, ctx.astPending...)
	pr.templateShapes = ctx.shapes
	ctx.astPending = nil
	return pr, nil
}

// Generated sums publish their declaration shape directly for the checker.
func registerSumShape(ctx *templateContext, d EnumDecl) {
	shape := sourceInstanceDescriptor{Kind: sourceSum, Owner: "Option", Arguments: []string{d.Variants[0].Params[0].Type}}
	if d.Variants[0].Name == "Ok" {
		shape.Owner = "Result"
		shape.Arguments = append(shape.Arguments, d.Variants[1].Params[0].Type)
	}
	ctx.shapes[d.Name] = shape
}
func (p *Parser) peek() Token { return p.ts[p.i] }
func (p *Parser) prev() Token { return p.ts[p.i-1] }
func (p *Parser) take() Token {
	t := p.peek()
	if p.i < len(p.ts)-1 {
		p.i++
	}
	return t
}
func (p *Parser) check(k string) bool { return p.peek().Kind == k }
func (p *Parser) match(k string) bool {
	if p.check(k) {
		p.take()
		return true
	}
	return false
}
func (p *Parser) need(k, msg string) (Token, error) {
	if p.check(k) {
		return p.take(), nil
	}
	if p.check("?") {
		return Token{}, diag(p.peek().Pos, propagationFormError)
	}
	if p.check("..") {
		return Token{}, diag(p.peek().Pos, rangeDelimiterError)
	}
	return Token{}, diag(p.peek().Pos, "%s; found %q", msg, p.peek().Text)
}
func (p *Parser) statement() (Stmt, error) {
	t := p.peek()
	// Destructuring belongs to the grammar, not the source-token rewriter.
	start := p.i
	decl := t.Kind == "let" || t.Kind == "var"
	if decl {
		start++
	}
	if _, n := tupleTargets(p.ts, start); n > 0 {
		if decl || t.Kind == "IDENT" {
			return p.tupleUnpack(t.Pos, decl, t.Kind == "var")
		}
	}
	if p.match("enum") {
		return p.enumDecl(t.Pos)
	}
	if p.match("match") {
		return p.matchStatement(t.Pos)
	}
	if p.match("fn") {
		return p.fn(t.Pos)
	}
	if p.match("struct") {
		return p.structDecl(t.Pos)
	}
	if p.match("class") || p.match("interface") || p.match("trait") {
		return p.classDecl(t.Pos, t.Kind)
	}
	if p.match("let") || p.match("var") {
		mut := p.prev().Text == "var"
		v, e := p.variable(t.Pos, mut)
		if e != nil {
			return nil, e
		}
		if p.match("?") {
			v, e = p.parsePropagation(v.(VarDecl))
			if e != nil {
				return nil, e
			}
		}
		if _, e = p.need("NEWLINE", "expected end of statement"); e != nil {
			return nil, e
		}
		return v, nil
	}
	if p.match("if") {
		return p.ifStmt(t.Pos)
	}
	if p.match("while") {
		return p.whileStmt(t.Pos)
	}
	if p.match("for") {
		return p.forStmt(t.Pos)
	}
	if p.match("throw") {
		v, e := p.expression(0)
		if e != nil {
			return nil, e
		}
		if _, e := p.need("NEWLINE", "expected end of statement"); e != nil {
			return nil, e
		}
		return Throw{base{t.Pos}, v}, nil
	}
	if p.match("try") {
		return p.tryStatement(t.Pos)
	}
	if p.match("with") {
		return p.withStatement(t.Pos)
	}
	if p.match("return") {
		var x Expr
		if !p.check("NEWLINE") {
			var e error
			x, e = p.expression(0)
			if e != nil {
				return nil, e
			}
		}
		if p.match(",") {
			n := tupleArity(p.returnType)
			if n == 0 {
				return nil, diag(t.Pos, "multiple return values require a tuple return type")
			}
			fields := map[string]Expr{tupleField(n, 0): x}
			for j := 1; j < n; j++ {
				if j > 1 && !p.match(",") {
					return nil, diag(t.Pos, "tuple return arity mismatch")
				}
				v, err := p.expression(0)
				if err != nil {
					return nil, err
				}
				fields[tupleField(n, j)] = v
			}
			if p.check(",") {
				return nil, diag(t.Pos, "tuple return arity mismatch")
			}
			x = StructLit{base{t.Pos}, p.returnType, fields}
		}
		if _, e := p.need("NEWLINE", "expected end of statement"); e != nil {
			return nil, e
		}
		return Return{base{t.Pos}, x}, nil
	}
	if p.match("break") || p.match("continue") {
		k := p.prev().Text
		if _, e := p.need("NEWLINE", "expected end of statement"); e != nil {
			return nil, e
		}
		return Flow{base{t.Pos}, k}, nil
	}
	x, e := p.expression(0)
	if e != nil {
		return nil, e
	}
	if p.match("=") || p.match(":=") || p.match("+=") || p.match("-=") || p.match("*=") || p.match("/=") || p.match("%=") || p.match("++") || p.match("--") || p.match("&=") || p.match("|=") || p.match("^=") || p.match("<<=") || p.match(">>=") {
		op := p.prev().Kind
		var v Expr
		if op != "++" && op != "--" {
			v, e = p.expression(0)
			if e != nil {
				return nil, e
			}
		} else {
			v = Lit{base{t.Pos}, int64(1)}
		}
		if _, e := p.need("NEWLINE", "expected end of statement"); e != nil {
			return nil, e
		}
		if op == ":=" {
			n, ok := x.(Name)
			if !ok {
				return nil, diag(t.Pos, "short declaration requires a name")
			}
			return VarDecl{base{t.Pos}, n.S, "", v, true, new(int)}, nil
		}
		return Assign{base{t.Pos}, x, op, v}, nil
	}
	if _, e := p.need("NEWLINE", "expected end of statement"); e != nil {
		return nil, e
	}
	return ExprStmt{base{t.Pos}, x}, nil
}
func (p *Parser) block() ([]Stmt, error) {
	if _, e := p.need(":", "expected ':' to begin block"); e != nil {
		return nil, e
	}
	if _, e := p.need("NEWLINE", "expected a new line after ':'"); e != nil {
		return nil, e
	}
	if _, e := p.need("INDENT", "expected an indented block"); e != nil {
		return nil, e
	}
	var b []Stmt
	for !p.check("DEDENT") && !p.check("EOF") {
		if p.match("NEWLINE") {
			continue
		}
		s, e := p.statement()
		if e != nil {
			return nil, e
		}
		b = appendParsedStatement(b, s)
	}
	if _, e := p.need("DEDENT", "expected end of block"); e != nil {
		return nil, e
	}
	return b, nil
}
func (p *Parser) typeName() (string, error) {
	if p.match("[") {
		if _, e := p.need("]", "expected ']' in slice type"); e != nil {
			return "", e
		}
		t, e := p.typeName()
		if e != nil {
			return "", e
		}
		return "[]" + t, nil
	}
	if p.check("IDENT") && p.peek().Text == "map" {
		p.take()
		if _, e := p.need("[", "expected '[' after map"); e != nil {
			return "", e
		}
		key, e := p.typeName()
		if e != nil {
			return "", e
		}
		if _, e = p.need("]", "expected ']' after map key type"); e != nil {
			return "", e
		}
		value, e := p.typeName()
		if e != nil {
			return "", e
		}
		return "map[" + key + "]" + value, nil
	}
	t, e := p.need("IDENT", "expected type name")
	if e != nil {
		return "", e
	}
	name, e := p.sumName(t)
	if e != nil {
		return "", e
	}
	switch name {
	case "int64":
		name = "int"
	case "float":
		name = "float64"
	}
	for p.match("?") {
		if name == "void" {
			return "", diag(t.Pos, "void cannot be nullable")
		}
		name = p.sums.declare(Token{"IDENT", "Option", t.Pos}, name, "")
	}
	return name, nil
}

func (p *Parser) fn(pos Pos) (Stmt, error) { return p.functionDecl(pos, false) }
func (p *Parser) functionDecl(pos Pos, signatureOnly bool) (Stmt, error) {
	n, e := p.need("IDENT", "expected function name")
	if e != nil {
		return nil, e
	}
	if _, e = p.need("(", "expected '('"); e != nil {
		return nil, e
	}
	var ps []Param
	sawDefault := false
	for !p.check(")") && !p.check("EOF") {
		var a Token
		if p.check("self") {
			a = p.take()
		} else {
			a, e = p.need("IDENT", "expected parameter name")
			if e != nil {
				return nil, e
			}
		}
		ty := ""
		if p.match(":") {
			ty, e = p.typeName()
			if e != nil {
				return nil, e
			}
		} else if a.Text == "self" {
			ty = "Self"
		} else {
			return nil, diag(a.Pos, "expected ':' after parameter name")
		}
		var def Expr
		if p.match("=") {
			if signatureOnly || a.Text == "self" {
				return nil, diag(a.Pos, "defaults are supported only on free functions")
			}
			def, e = p.expression(0)
			if e != nil {
				return nil, e
			}
			if !literalDefault(def) {
				return nil, diag(a.Pos, "default must be a scalar literal")
			}
			sawDefault = true
		} else if sawDefault {
			return nil, diag(a.Pos, "required parameter after default parameter")
		}
		ps = append(ps, Param{Name: a.Text, Type: ty, Default: def, Binding: new(int)})
		if !p.match(",") {
			break
		}
	}
	if _, e = p.need(")", "expected ')'"); e != nil {
		return nil, e
	}
	ret := "void"
	if p.match("->") {
		r, e := p.typeName()
		if e != nil {
			return nil, e
		}
		ret = r
	}
	if signatureOnly {
		if _, e = p.need("NEWLINE", "interface method signature must not have a body"); e != nil {
			return nil, e
		}
		return FnDecl{base{pos}, n.Text, ps, ret, nil}, nil
	}
	outerRet := p.returnType
	p.returnType = ret
	b, e := p.block()
	p.returnType = outerRet
	return FnDecl{base{pos}, n.Text, ps, ret, b}, e
}
func (p *Parser) structDecl(pos Pos) (Stmt, error) {
	n, e := p.need("IDENT", "expected struct name")
	if e != nil {
		return nil, e
	}
	if _, e = p.need(":", "expected ':' after struct name"); e != nil {
		return nil, e
	}
	p.match("NEWLINE")
	if _, e = p.need("INDENT", "expected indented struct fields"); e != nil {
		return nil, e
	}
	var fs []Param
	for !p.check("DEDENT") && !p.check("EOF") {
		f, e := p.need("IDENT", "expected field name")
		if e != nil {
			return nil, e
		}
		if _, e = p.need(":", "expected ':' after field"); e != nil {
			return nil, e
		}
		ty, e := p.typeName()
		if e != nil {
			return nil, e
		}
		fs = append(fs, Param{Name: f.Text, Type: ty, Binding: new(int)})
		p.match("NEWLINE")
	}
	p.match("DEDENT")
	return StructDecl{base{pos}, n.Text, fs}, nil
}
func (p *Parser) classDecl(pos Pos, flavor string) (Stmt, error) {
	n, e := p.need("IDENT", "expected class name")
	if e != nil {
		return nil, e
	}
	parent := ""
	if p.match("extends") {
		q, er := p.need("IDENT", "expected parent class name")
		if er != nil {
			return nil, er
		}
		parent = q.Text
	}
	c := ClassDecl{base: base{pos}, Name: n.Text, Parent: parent, Flavor: flavor}
	for p.check("implements") || p.check("with") {
		k := p.take().Kind
		if flavor != "class" {
			return nil, diag(pos, "only classes can implement interfaces or use traits")
		}
		for {
			q, err := p.need("IDENT", "expected interface or trait name")
			if err != nil {
				return nil, err
			}
			if k == "implements" {
				c.Interfaces = append(c.Interfaces, q.Text)
			} else {
				c.Traits = append(c.Traits, q.Text)
			}
			if !p.match(",") {
				break
			}
		}
	}
	if flavor != "class" && parent != "" {
		return nil, diag(pos, "interfaces and traits do not extend classes")
	}
	if _, e = p.need(":", "expected ':' after class name"); e != nil {
		return nil, e
	}
	p.match("NEWLINE")
	if _, e = p.need("INDENT", "expected indented class body"); e != nil {
		return nil, e
	}
	for !p.check("DEDENT") && !p.check("EOF") {
		if p.match("NEWLINE") {
			continue
		}
		vis := "public"
		if p.match("private") {
			vis = "private"
		} else if p.match("protected") {
			vis = "protected"
		} else {
			p.match("public")
		}
		isStatic := p.match("static")
		if p.match("fn") {
			f, er := p.functionDecl(p.prev().Pos, flavor == "interface")
			if er != nil {
				return nil, er
			}
			fn := f.(FnDecl)
			if flavor != "class" && (isStatic || vis != "public" || fn.Name == "init") {
				return nil, diag(fn.At(), "interface and trait methods must be public instance methods, not constructors")
			}
			if isStatic {
				if fn.Name == "init" {
					return nil, diag(fn.At(), "init cannot be static")
				}
				for _, a := range fn.Params {
					if a.Name == "self" {
						return nil, diag(fn.At(), "static methods cannot declare self")
					}
				}
			} else if len(fn.Params) > 0 && fn.Params[0].Name == "self" {
				fn.Params[0].Type = c.Name
			} else {
				return nil, diag(fn.At(), "class methods must declare self as their first parameter")
			}
			c.Methods = append(c.Methods, ClassMethod{fn, vis, isStatic})
			continue
		}
		if isStatic {
			return nil, diag(p.peek().Pos, "static must precede fn")
		}
		if flavor != "class" {
			return nil, diag(p.peek().Pos, "interfaces and traits cannot declare fields")
		}
		field, er := p.need("IDENT", "expected class field or method")
		if er != nil {
			return nil, er
		}
		if _, er = p.need(":", "expected ':' after field name"); er != nil {
			return nil, er
		}
		typ, er := p.typeName()
		if er != nil {
			return nil, er
		}
		c.Fields = append(c.Fields, ClassField{field.Text, typ, vis})
		p.match("NEWLINE")
	}
	p.match("DEDENT")
	return c, nil
}

func (p *Parser) variable(pos Pos, mut bool) (Stmt, error) {
	n, e := p.need("IDENT", "expected variable name")
	if e != nil {
		return nil, e
	}
	ty := ""
	if p.match(":") {
		t, e := p.typeName()
		if e != nil {
			return nil, e
		}
		ty = t
	}
	var v Expr
	if p.match("=") {
		v, e = p.expression(0)
		if e != nil {
			return nil, e
		}
	} else if !mut {
		return nil, diag(pos, "'let' declarations require an initializer")
	}
	return VarDecl{base{pos}, n.Text, ty, v, mut, new(int)}, nil
}
func (p *Parser) ifStmt(pos Pos) (Stmt, error) {
	c, e := p.expression(0)
	if e != nil {
		return nil, e
	}
	a, e := p.block()
	if e != nil {
		return nil, e
	}
	var b []Stmt
	if p.match("else") {
		if p.check("if") {
			return nil, diag(p.prev().Pos, "'else if' is unsupported; use 'elif'")
		}
		b, e = p.block()
		if e != nil {
			return nil, e
		}
	} else if p.match("elif") {
		nested, e := p.ifStmt(p.prev().Pos)
		if e != nil {
			return nil, e
		}
		b = []Stmt{nested}
	}
	return If{base{pos}, c, a, b}, nil
}
func (p *Parser) whileStmt(pos Pos) (Stmt, error) {
	c, e := p.expression(0)
	if e != nil {
		return nil, e
	}
	b, e := p.block()
	return While{base{pos}, c, b}, e
}
func (p *Parser) forStmt(pos Pos) (Stmt, error) { // Go-like for init; condition; post
	if p.check("IDENT") && p.i+1 < len(p.ts) && p.ts[p.i+1].Kind == "," {
		return nil, diag(pos, "for-in loop requires one binding")
	}
	if p.check("IDENT") && p.i+1 < len(p.ts) && p.ts[p.i+1].Kind == "IDENT" && p.ts[p.i+1].Text == "in" {
		item := p.take().Text
		p.take()
		sequence, e := p.expression(0)
		if e != nil {
			return nil, e
		}
		if p.match("..") {
			end, err := p.expression(0)
			if err != nil {
				return nil, err
			}
			body, err := p.block()
			if err != nil {
				return nil, err
			}
			return lowerRangeLoop(pos, item, sequence, end, body), nil
		}
		body, e := p.block()
		if e != nil {
			return nil, e
		}
		b := base{pos}
		hidden := fmt.Sprintf("__tj_local_iter_%d_%d", pos.Line, pos.Col)
		seq, idx := Name{b, hidden + "_seq", new(int)}, Name{b, hidden + "_index", new(int)}
		loop := For{b, VarDecl{b, idx.S, "int", Lit{b, int64(0)}, true, new(int)}, Binary{b, "<", idx, Call{b, Name{b, "sequenceLen", new(int)}, []Expr{seq}, nil}}, Assign{b, idx, "+=", Lit{b, int64(1)}}, append([]Stmt{VarDecl{b, item, "", Index{b, seq, idx, new(bool)}, false, new(int)}}, body...)}
		return If{b, Lit{b, true}, []Stmt{VarDecl{b, seq.S, "", Call{b, Name{b, "iterationSequence", new(int)}, []Expr{sequence}, nil}, false, new(int)}, loop}, nil}, nil
	}
	var init Stmt
	if !p.check(";") {
		x, e := p.statementInline()
		if e != nil {
			return nil, e
		}
		init = x
	}
	if _, e := p.need(";", "expected ';' after for initializer"); e != nil {
		return nil, e
	}
	c, e := p.expression(0)
	if e != nil {
		return nil, e
	}
	if _, e = p.need(";", "expected ';' after for condition"); e != nil {
		return nil, e
	}
	var post Stmt
	if !p.check(":") {
		post, e = p.statementInline()
		if e != nil {
			return nil, e
		}
	}
	b, e := p.block()
	return For{base{pos}, init, c, post, b}, e
}
func (p *Parser) statementInline() (Stmt, error) {
	t := p.peek()
	if p.match("let") || p.match("var") {
		return p.variable(t.Pos, p.prev().Text == "var")
	}
	x, e := p.expression(0)
	if e != nil {
		return nil, e
	}
	if p.match(":=") || p.match("=") || p.match("+=") || p.match("-=") || p.match("*=") || p.match("/=") || p.match("%=") || p.match("++") || p.match("--") || p.match("&=") || p.match("|=") || p.match("^=") || p.match("<<=") || p.match(">>=") {
		op := p.prev().Kind
		var v Expr
		if op == "++" || op == "--" {
			v = Lit{base{t.Pos}, int64(1)}
		} else {
			v, e = p.expression(0)
			if e != nil {
				return nil, e
			}
		}
		if op == ":=" {
			n, ok := x.(Name)
			if !ok {
				return nil, diag(t.Pos, "short declaration requires a name")
			}
			return VarDecl{base{t.Pos}, n.S, "", v, true, new(int)}, nil
		}
		return Assign{base{t.Pos}, x, op, v}, nil
	}
	return ExprStmt{base{t.Pos}, x}, nil
}

var prec = map[string]int{"||": 1, "&&": 2, "|": 3, "^": 4, "&": 5, "==": 6, "!=": 6, "<": 7, "<=": 7, ">": 7, ">=": 7, "<<": 8, ">>": 8, "+": 9, "-": 9, "*": 10, "/": 10, "%": 10}

const unaryPrecedence = 11

// Interpolation is explicit (f"...") so existing braces remain literal.
// Expressions are lexed with the existing lexer and evaluated exactly once.
func interpolationExpr(t Token) (Expr, error) {
	raw := t.Text[1 : len(t.Text)-1]
	var result Expr = Lit{base{t.Pos}, ""}
	var literal strings.Builder
	flush := func() error {
		value, err := unquoteTJ("\"" + literal.String() + "\"")
		if err != nil {
			return diag(t.Pos, "invalid interpolation literal: %v", err)
		}
		if value != "" {
			result = Binary{base{t.Pos}, "+", result, Lit{base{t.Pos}, value}}
		}
		literal.Reset()
		return nil
	}
	for i := 0; i < len(raw); {
		c := raw[i]
		if c == '\\' && i+1 < len(raw) {
			literal.WriteString(raw[i : i+2])
			i += 2
			continue
		}
		if (c == '{' || c == '}') && i+1 < len(raw) && raw[i+1] == c {
			literal.WriteByte(c)
			i += 2
			continue
		}
		if c == '}' {
			return nil, diag(t.Pos, "unmatched interpolation brace")
		}
		if c != '{' {
			literal.WriteByte(c)
			i++
			continue
		}
		if err := flush(); err != nil {
			return nil, err
		}
		start := i + 1
		i = start
		for i < len(raw) && raw[i] != '}' && raw[i] != '{' {
			i++
		}
		if i == len(raw) || raw[i] != '}' {
			return nil, diag(t.Pos, "unterminated or nested interpolation expression")
		}
		field := strings.TrimSpace(raw[start:i])
		i++
		if field == "" {
			return nil, diag(t.Pos, "empty interpolation expression")
		}
		ts, err := Lex(field)
		if err != nil {
			return nil, diag(t.Pos, "invalid interpolation expression: %v", err)
		}
		for j := range ts {
			ts[j].Pos = t.Pos
		}
		inner := &Parser{ts: ts}
		expr, err := inner.expression(0)
		if err != nil {
			return nil, err
		}
		if !inner.check("NEWLINE") {
			return nil, diag(t.Pos, "invalid interpolation expression")
		}
		result = Binary{base{t.Pos}, "+", result, Call{base{t.Pos}, Name{base{t.Pos}, "toString", new(int)}, []Expr{expr}, nil}}
	}
	if err := flush(); err != nil {
		return nil, err
	}
	return result, nil
}

func (p *Parser) expression(min int) (Expr, error) {
	t := p.take()
	var x Expr
	switch t.Kind {
	case "..":
		return nil, diag(t.Pos, rangeDelimiterError)
	case "NUMBER":
		if strings.ContainsAny(t.Text, ".eE") {
			v, e := strconv.ParseFloat(t.Text, 64)
			if e != nil {
				return nil, diag(t.Pos, "invalid number %q", t.Text)
			}
			x = Lit{base{t.Pos}, v}
		} else {
			v, e := strconv.ParseInt(t.Text, 10, 64)
			if e != nil {
				return nil, diag(t.Pos, "invalid integer %q", t.Text)
			}
			x = Lit{base{t.Pos}, v}
		}
	case "FSTRING":
		v, e := interpolationExpr(t)
		if e != nil {
			return nil, e
		}
		x = v
	case "STRING":
		v, e := unquoteTJ(t.Text)
		if e != nil && t.Text[0] == '`' {
			v = strings.Trim(t.Text, "`")
			e = nil
		}
		if e != nil {
			return nil, diag(t.Pos, "invalid string: %v", e)
		}
		x = Lit{base{t.Pos}, v}
	case "true", "false":
		x = Lit{base{t.Pos}, t.Text == "true"}
	case "IDENT", "self":
		name, e := p.sumName(t)
		if e != nil {
			return nil, e
		}
		x = Name{base{t.Pos}, name, new(int)}
	case "-", "!", "~":
		v, e := p.expression(unaryPrecedence)
		if e != nil {
			return nil, e
		}
		x = Unary{base{t.Pos}, t.Text, v}
	case "(":
		v, e := p.expression(0)
		if e != nil {
			return nil, e
		}
		if _, e = p.need(")", "expected ')'"); e != nil {
			return nil, e
		}
		x = v
	case "[":
		if p.check("]") && p.i+1 < len(p.ts) && (p.ts[p.i+1].Kind == "IDENT" || p.ts[p.i+1].Kind == "[") {
			p.i--
			typ, e := p.typeName()
			if e != nil {
				return nil, e
			}
			if _, e := p.need("{", "expected { after slice type"); e != nil {
				return nil, e
			}
			var a []Expr
			for !p.check("}") && !p.check("EOF") {
				v, e := p.expression(0)
				if e != nil {
					return nil, e
				}
				a = append(a, v)
				if !p.match(",") {
					break
				}
			}
			if _, e := p.need("}", "expected } after slice literal"); e != nil {
				return nil, e
			}
			x = Array{base{t.Pos}, a, typ}
			break
		}
		var a []Expr
		for !p.check("]") && !p.check("EOF") {
			v, e := p.expression(0)
			if e != nil {
				return nil, e
			}
			a = append(a, v)
			if !p.match(",") {
				break
			}
		}
		if _, e := p.need("]", "expected ']'"); e != nil {
			return nil, e
		}
		x = Array{base{t.Pos}, a, ""}
	case "{":
		m := MapLit{base: base{t.Pos}}
		for !p.check("}") && !p.check("EOF") {
			k, e := p.expression(0)
			if e != nil {
				return nil, e
			}
			if _, e = p.need(":", "expected ':' between map key and value"); e != nil {
				return nil, e
			}
			v, e := p.expression(0)
			if e != nil {
				return nil, e
			}
			m.Keys = append(m.Keys, k)
			m.Vals = append(m.Vals, v)
			if !p.match(",") {
				break
			}
		}
		if _, e := p.need("}", "expected '}'"); e != nil {
			return nil, e
		}
		x = m
	default:
		return nil, diag(t.Pos, "expected expression, found %q", t.Text)
	}
	for {
		if nm, ok := x.(Name); ok && p.match("{") {
			fields := map[string]Expr{}
			for !p.check("}") && !p.check("EOF") {
				f, e := p.need("IDENT", "expected struct field name")
				if e != nil {
					return nil, e
				}
				if _, e = p.need(":", "expected colon after struct field"); e != nil {
					return nil, e
				}
				v, e := p.expression(0)
				if e != nil {
					return nil, e
				}
				if _, exists := fields[f.Text]; exists {
					return nil, diag(f.Pos, "duplicate struct literal field %s", f.Text)
				}
				fields[f.Text] = v
				if !p.match(",") {
					break
				}
			}
			if _, e := p.need("}", "expected } after struct literal"); e != nil {
				return nil, e
			}
			x = StructLit{base{t.Pos}, nm.S, fields}
			continue
		}
		if p.match("(") {
			var a []Expr
			for !p.check(")") && !p.check("EOF") {
				v, e := p.expression(0)
				if e != nil {
					return nil, e
				}
				a = append(a, v)
				if !p.match(",") {
					break
				}
			}
			if _, e := p.need(")", "expected ')' after arguments"); e != nil {
				return nil, e
			}
			if n, ok := x.(Name); ok && (n.S == "asType" || n.S == "isType") && len(a) == 2 {
				if typ, ok := concreteTypeLiteral(a[1]); ok && reservedLocalName(typ) {
					return nil, diag(t.Pos, "reserved compiler type literal")
				}
			}
			x = Call{base{t.Pos}, x, a, new(Expr)}
			continue
		}
		if p.match("[") {
			i, e := p.expression(0)
			if e != nil {
				return nil, e
			}
			if _, e = p.need("]", "expected ']'"); e != nil {
				return nil, e
			}
			x = Index{base{t.Pos}, x, i, new(bool)}
			continue
		}
		if p.match(".") {
			n, e := p.need("IDENT", "expected field name after '.'")
			if e != nil {
				return nil, e
			}
			x = Field{base{t.Pos}, x, n.Text}
			continue
		}
		op := p.peek().Kind
		pr := prec[op]
		if pr == 0 || pr < min {
			break
		}
		opToken := p.take()
		r, e := p.expression(pr + 1)
		if e != nil {
			return nil, e
		}
		pos := t.Pos
		if isBitwiseBinary(op) {
			pos = opToken.Pos
		}
		x = Binary{base{pos}, op, x, r}
	}
	return x, nil
}

// Decode TJ's single-character \0 escape without confusing \\0.
func unquoteTJ(raw string) (string, error) {
	if len(raw) < 2 || raw[0] == '`' {
		return strconv.Unquote(raw)
	}
	var b strings.Builder
	for i := 0; i < len(raw); i++ {
		if raw[i] == '\\' && i+1 < len(raw) {
			if raw[i+1] == '0' {
				b.WriteString(`\x00`)
			} else {
				b.WriteString(raw[i : i+2])
			}
			i++
		} else {
			b.WriteByte(raw[i])
		}
	}
	return strconv.Unquote(b.String())
}

func asciiIdentLetter(c byte) bool { return c >= 'a' && c <= 'z' || c >= 'A' && c <= 'Z' }
