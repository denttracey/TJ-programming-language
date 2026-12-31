package tj

import "fmt"

const rangeDelimiterError = "'..' is only valid between two bounds in a for-in header"

// Evaluate both bounds in source order before introducing the immutable item.
// A signed index is incremented only when it is strictly below the saved end,
// so even an end of INT64_MAX cannot overflow the counter.
func lowerRangeLoop(pos Pos, item string, start, end Expr, body []Stmt) Stmt {
	b := base{pos}
	suffix := fmt.Sprintf("%d_%d", pos.Line, pos.Col)
	first := Name{b, "__tj_local_range_start_" + suffix, new(int)}
	last := Name{b, "__tj_local_range_end_" + suffix, new(int)}
	idx := Name{b, "__tj_local_range_index_" + suffix, new(int)}
	loop := For{b,
		VarDecl{b, idx.S, "int", first, true, new(int)},
		Binary{b, "<", idx, last},
		Assign{b, idx, "+=", Lit{b, int64(1)}},
		append([]Stmt{VarDecl{b, item, "int", idx, false, new(int)}}, body...),
	}
	return If{b, Lit{b, true}, []Stmt{
		VarDecl{base{start.At()}, first.S, "int", start, false, new(int)},
		VarDecl{base{end.At()}, last.S, "int", end, false, new(int)},
		loop,
	}, nil}
}

func concreteTypeLiteral(e Expr) (string, bool) {
	l, ok := e.(Lit)
	if !ok {
		return "", false
	}
	t, ok := l.V.(string)
	if t == "int64" {
		t = "int"
	}
	if t == "float" {
		t = "float64"
	}
	return t, ok
}

// Lower typed catches to a tag check and exact checked cast. A mismatched
// exception is rethrown unchanged, including its managed object identity.
func (p *Parser) tryStatement(pos Pos) (Stmt, error) {
	b := base{pos}
	prefix := fmt.Sprintf("__tj_local_finally_%d_%d", pos.Line, pos.Col)
	body, e := p.block()
	if e != nil {
		return nil, e
	}
	protected := body
	if p.match("catch") {
		name, e := p.need("IDENT", "expected catch variable")
		if e != nil {
			return nil, e
		}
		typ := "any"
		if p.check(":") && p.i+1 < len(p.ts) && p.ts[p.i+1].Kind != "NEWLINE" {
			p.take()
			typ, e = p.typeName()
			if e != nil {
				return nil, e
			}
			if typ == "string" {
				return nil, diag(name.Pos, "catch string is obsolete; catch Error")
			}
		}
		handler, e := p.block()
		if e != nil {
			return nil, e
		}
		catchName := name.Text
		if typ != "any" {
			catchName = prefix + "_caught"
			raw := Name{b, catchName, new(int)}
			literal := Lit{b, typ}
			condition := Call{b, Name{b, "isType", new(int)}, []Expr{raw, literal}, nil}
			cast := Call{b, Name{b, "asType", new(int)}, []Expr{raw, literal}, nil}
			handler = []Stmt{If{b, condition, append([]Stmt{VarDecl{b, name.Text, typ, cast, false, new(int)}}, handler...), []Stmt{Throw{b, raw}}}}
		}
		protected = []Stmt{TryCatch{b, body, catchName, handler, new(int)}}
	} else if !(p.check("IDENT") && p.peek().Text == "finally") {
		return nil, diag(pos, "expected catch or finally after try block")
	}
	if p.check("IDENT") && p.peek().Text == "finally" {
		p.take()
		cleanup, e := p.block()
		if e != nil {
			return nil, e
		}
		return lowerFinally(b, prefix, p.returnType, protected, cleanup)
	}
	return protected[0], nil
}

// A with header lists cleanup calls in acquisition order. Nest the existing
// unwind so each cleanup runs even if an inner one throws.
func (p *Parser) withStatement(pos Pos) (Stmt, error) {
	b := base{pos}
	var cleanups []Stmt
	for {
		expr, err := p.expression(0)
		if err != nil {
			return nil, err
		}
		if _, ok := expr.(Call); !ok {
			return nil, diag(expr.At(), "with requires a cleanup call")
		}
		cleanups = append(cleanups, ExprStmt{base{expr.At()}, expr})
		if !p.match(",") {
			break
		}
	}
	body, err := p.block()
	if err != nil {
		return nil, err
	}
	for i := len(cleanups) - 1; i >= 0; i-- {
		prefix := fmt.Sprintf("__tj_local_finally_with_%d_%d_%d", pos.Line, pos.Col, i)
		unwind, err := lowerFinally(b, prefix, p.returnType, body, []Stmt{cleanups[i]})
		if err != nil {
			return nil, err
		}
		body = []Stmt{unwind}
	}
	return body[0], nil
}

// A one-shot loop turns abrupt exits into explicit control states. Return
// values are evaluated before cleanup; internal loops retain their own flow.
// The outer catch holds a pending exception in a normal rooted local while
// cleanup executes outside that catch, so cleanup can override any exit.
type finallyLower struct {
	b                          base
	reason, value              Name
	ret                        string
	returns, breaks, continues bool
}

func (f *finallyLower) set(code int64) Stmt { return Assign{f.b, f.reason, "=", Lit{f.b, code}} }
func (f *finallyLower) branch(code int64, body []Stmt) Stmt {
	return If{f.b, Binary{f.b, "==", f.reason, Lit{f.b, code}}, body, nil}
}
func (f *finallyLower) guard() Stmt {
	return If{f.b, Binary{f.b, "!=", f.reason, Lit{f.b, int64(0)}}, []Stmt{Flow{f.b, "break"}}, nil}
}
func (f *finallyLower) rewrite(ss []Stmt, depth int) ([]Stmt, error) {
	var out []Stmt
	for _, s := range ss {
		switch x := s.(type) {
		case Return:
			if (f.ret == "void" || f.ret == "") != (x.X == nil) {
				return nil, diag(x.At(), "return value does not match function result")
			}
			f.returns = true
			if x.X != nil {
				out = append(out, Assign{f.b, f.value, "=", x.X})
			}
			out = append(out, f.set(1), Flow{f.b, "break"})
		case Flow:
			if depth > 0 {
				out = append(out, s)
				continue
			}
			if x.Kind == "break" {
				f.breaks = true
				out = append(out, f.set(2))
			} else {
				f.continues = true
				out = append(out, f.set(3))
			}
			out = append(out, Flow{f.b, "break"})
		case MatchStmt:
			for i := range x.Arms {
				a, e := f.rewrite(x.Arms[i].Body, depth)
				if e != nil {
					return nil, e
				}
				x.Arms[i].Body = a
			}
			out = append(out, x)
		case If:
			a, e := f.rewrite(x.Then, depth)
			if e != nil {
				return nil, e
			}
			z, e := f.rewrite(x.Else, depth)
			if e != nil {
				return nil, e
			}
			x.Then = a
			x.Else = z
			out = append(out, x)
		case While:
			a, e := f.rewrite(x.Body, depth+1)
			if e != nil {
				return nil, e
			}
			x.Body = a
			out = append(out, x, f.guard())
		case For:
			a, e := f.rewrite(x.Body, depth+1)
			if e != nil {
				return nil, e
			}
			x.Body = a
			out = append(out, x, f.guard())
		case TryCatch:
			a, e := f.rewrite(x.Body, depth)
			if e != nil {
				return nil, e
			}
			z, e := f.rewrite(x.Handler, depth)
			if e != nil {
				return nil, e
			}
			x.Body = a
			x.Handler = z
			out = append(out, x)
		default:
			out = append(out, s)
		}
	}
	return out, nil
}
func lowerFinally(b base, prefix, ret string, protected, cleanup []Stmt) (Stmt, error) {
	definite := definitelyReturns(protected)
	f := finallyLower{b: b, reason: Name{b, prefix + "_reason", new(int)}, value: Name{b, prefix + "_result", new(int)}, ret: ret}
	body, e := f.rewrite(protected, 0)
	if e != nil {
		return nil, e
	}
	saved := Name{b, prefix + "_error", new(int)}
	caught := Name{b, prefix + "_pending", new(int)}
	stmts := []Stmt{VarDecl{b, f.reason.S, "int", Lit{b, int64(0)}, true, new(int)}, VarDecl{b, saved.S, "any", Lit{b, ""}, true, new(int)}}
	if f.returns && ret != "void" && ret != "" {
		stmts = append(stmts, VarDecl{b, f.value.S, ret, nil, true, new(int)})
	}
	loop := While{b, Lit{b, true}, append(body, Flow{b, "break"})}
	stmts = append(stmts, TryCatch{b, []Stmt{loop}, caught.S, []Stmt{Assign{b, saved, "=", caught}, f.set(4)}, new(int)})
	// Cleanup gets its own lexical scope, like a catch body.
	stmts = append(stmts, If{b, Lit{b, true}, cleanup, nil}, f.branch(4, []Stmt{Throw{b, saved}}))
	if f.returns {
		var value Expr
		if ret != "void" && ret != "" {
			value = f.value
		}
		stmts = append(stmts, f.branch(1, []Stmt{Return{b, value}}))
	}
	if f.breaks {
		stmts = append(stmts, f.branch(2, []Stmt{Flow{b, "break"}}))
	}
	if f.continues {
		stmts = append(stmts, f.branch(3, []Stmt{Flow{b, "continue"}}))
	}
	if definite && !f.breaks && !f.continues {
		stmts = append(stmts, throwCheckedError(b, "InvalidControlFlow", "unreachable finally continuation"))
	}
	return If{b, Lit{b, true}, stmts, nil}, nil
}

func throwCheckedError(b base, code, message string) Throw {
	return Throw{b, Call{b, Name{b, "Error", new(int)}, []Expr{Lit{b, code}, Lit{b, message}}, nil}}
}
