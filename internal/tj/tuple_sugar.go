package tj

import (
	"fmt"
	"strings"
)

const tupleMaxArity = 16

func tupleName(n int) string {
	if n == 2 {
		return "Tuple"
	}
	return fmt.Sprintf("__tj_local_tuple_type_%d", n)
}
func tupleField(n, i int) string {
	if n == 2 {
		return []string{"__tj_local_tuple_a", "__tj_local_tuple_b"}[i]
	}
	return fmt.Sprintf("__tj_local_tuple_%d_%02d", n, i)
}
func tupleArity(t string) int {
	for n := 2; n <= tupleMaxArity; n++ {
		name := tupleName(n)
		if strings.HasPrefix(t, fmt.Sprintf("__tj_local_template_%d_%s_", len(name), name)) {
			return n
		}
	}
	return 0
}
func (c *templateContext) builtinTemplate(name string) {
	if _, ok := c.defs[name]; ok {
		return
	}
	if name == "Tuple" {
		c.builtinTuple(2)
		return
	}
	if name != "Callable" {
		return
	}
	c.builtinCallable(1, false)
}
func (c *templateContext) builtinTuple(n int) {
	name := tupleName(n)
	if _, ok := c.defs[name]; ok {
		return
	}
	var src strings.Builder
	src.WriteString("struct Tuple:\n")
	params := []string{}
	for j := 0; j < n; j++ {
		p := fmt.Sprintf("T%d", j)
		params = append(params, p)
		fmt.Fprintf(&src, "    field%d: %s\n", j, p)
	}
	ts, e := Lex(src.String())
	if e != nil {
		panic(e)
	}
	ts[1].Text = name
	for i := range ts {
		for j := 0; j < n; j++ {
			if ts[i].Text == fmt.Sprintf("field%d", j) {
				ts[i].Text = tupleField(n, j)
				break
			}
		}
	}
	c.defs[name] = bindTemplate(params, ts[:len(ts)-1], nil)
}

// Find an untyped identifier list followed by '='. Only statement-level callers use this.
func tupleTargets(ts []Token, i int) (int, int) {
	start := i
	for i+1 < len(ts) && ts[i].Kind == "IDENT" && ts[i+1].Kind == "," {
		i += 2
	}
	if i > start && i+1 < len(ts) && ts[i].Kind == "IDENT" && ts[i+1].Kind == "=" {
		return i + 1, (i-start)/2 + 1
	}
	return 0, 0
}
func (c *templateContext) tupleSugar(ts []Token) ([]Token, error) {
	var out []Token
	for i := 0; i < len(ts); {
		t := ts[i]
		i++
		if t.Kind == "->" && i < len(ts) && ts[i].Kind == "(" {
			i++
			start := i
			depth := 0
			n := 1
			for i < len(ts) && !(ts[i].Kind == ")" && depth == 0) {
				v := ts[i]
				if v.Kind == "[" {
					depth++
				}
				if v.Kind == "]" {
					depth--
				}
				if v.Kind == "," && depth == 0 {
					n++
				}
				if v.Kind == "NEWLINE" || v.Kind == "EOF" {
					return nil, diag(t.Pos, "unterminated tuple return type")
				}
				i++
			}
			if i >= len(ts) || n < 2 || n > tupleMaxArity {
				return nil, diag(t.Pos, "multiple returns require 2 to 16 result types")
			}
			c.builtinTuple(n)
			out = append(out, t, Token{"IDENT", tupleName(n), t.Pos}, Token{"[", "[", t.Pos})
			out = append(out, ts[start:i]...)
			out = append(out, Token{"]", "]", ts[i].Pos})
			i++
			continue
		}
		if t.Kind == "IDENT" && i < len(ts) && ts[i].Kind == "[" {
			if t.Text == "Tuple" {
				c.builtinTemplate("Tuple")
			} else if t.Text == "Callable" || t.Text == "fnref" || t.Text == "bind" {
				c.builtinTemplate("Callable")
			}
		}
		out = append(out, t)
	}
	return out, nil
}

// Parser-owned destructuring node. Flatten it when appending to a lexical
// body, before namespace/enum/checker traversal. This keeps the original
// binding scope and evaluates the source exactly once.
type tupleUnpackStmt struct {
	base
	Targets          []Token
	Value            Expr
	Declare, Mutable bool
}

func (tupleUnpackStmt) stmt() {}
func (p *Parser) tupleUnpack(pos Pos, declare, mutable bool) (Stmt, error) {
	if declare {
		p.take()
	}
	var names []Token
	seen := map[string]bool{}
	for {
		n, e := p.need("IDENT", "expected tuple target")
		if e != nil {
			return nil, e
		}
		if seen[n.Text] {
			return nil, diag(n.Pos, "duplicate tuple assignment target")
		}
		seen[n.Text] = true
		names = append(names, n)
		if len(names) > tupleMaxArity {
			return nil, diag(pos, "tuple destructuring supports at most 16 targets")
		}
		if !p.match(",") {
			break
		}
	}
	if _, e := p.need("=", "expected '=' after tuple targets"); e != nil {
		return nil, e
	}
	v, e := p.expression(0)
	if e != nil {
		return nil, e
	}
	if _, e = p.need("NEWLINE", "expected end of tuple destructuring"); e != nil {
		return nil, e
	}
	return tupleUnpackStmt{base{pos}, names, v, declare, mutable}, nil
}
func appendParsedStatement(body []Stmt, s Stmt) []Stmt {
	if p, ok := s.(propagationStmt); ok {
		return append(body, p.lowered...)
	}
	u, ok := s.(tupleUnpackStmt)
	if !ok {
		return append(body, s)
	}
	b := u.base
	tmp := Name{b, fmt.Sprintf("__tj_local_tuple_unpack_%d_%d", b.P.Line, b.P.Col), new(int)}
	body = append(body, VarDecl{b, tmp.S, "", u.Value, false, new(int)})
	for i, n := range u.Targets {
		at := base{n.Pos}
		v := Field{at, tmp, tupleField(len(u.Targets), i)}
		if u.Declare {
			body = append(body, VarDecl{at, n.Text, "", v, u.Mutable, new(int)})
		} else {
			body = append(body, Assign{at, Name{at, n.Text, new(int)}, "=", v})
		}
	}
	return body
}
