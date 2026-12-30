package tj

import (
	"fmt"
	"strings"
)

const localFunctionPrefix = "__tj_local_"

// Source sugar is lowered before checking, bytecode compilation or native IR.
// Only trailing literal defaults and noncapturing, direct local functions are
// supported. No argument reordering or implicit capture occurs.
func lowerSourceSugar(p *Program) error {
	defaults := map[string][]Param{}
	var roots []Stmt
	for _, stmt := range p.Stmts {
		f, ok := stmt.(FnDecl)
		if !ok {
			roots = append(roots, stmt)
			continue
		}
		locals := map[string]string{}
		var body []Stmt
		var helpers []FnDecl
		for _, child := range f.Body {
			if h, yes := child.(FnDecl); yes {
				if _, exists := locals[h.Name]; exists {
					return diag(h.At(), "duplicate local function %s", h.Name)
				}
				generated := fmt.Sprintf("%s%d_%s_%s", localFunctionPrefix, len(f.Name), f.Name, h.Name)
				locals[h.Name] = generated
				h.Name = generated
				helpers = append(helpers, h)
			} else {
				body = append(body, child)
			}
		}
		f.Body = body
		if len(locals) > 0 {
			var err error
			f.Body, err = rewriteSugarBody(f.Body, locals, nil)
			if err != nil {
				return err
			}
			for i := range helpers {
				helpers[i].Body, err = rewriteSugarBody(helpers[i].Body, locals, nil)
				if err != nil {
					return err
				}
			}
		}
		roots = append(roots, f)
		for _, h := range helpers {
			roots = append(roots, h)
		}
	}
	for _, s := range roots {
		switch x := s.(type) {
		case FnDecl:
			for _, a := range x.Params {
				if a.Default != nil {
					defaults[x.Name] = x.Params
					break
				}
			}
		case ClassDecl:
			for _, m := range x.Methods {
				for _, a := range m.Fn.Params {
					if a.Default != nil {
						return diag(m.Fn.At(), "defaults are supported only on free functions")
					}
				}
			}
		}
	}
	for i, s := range roots {
		switch x := s.(type) {
		case FnDecl:
			body, err := rewriteSugarBody(x.Body, nil, defaults)
			if err != nil {
				return err
			}
			x.Body = body
			roots[i] = x
		case ClassDecl:
			for j := range x.Methods {
				body, err := rewriteSugarBody(x.Methods[j].Fn.Body, nil, defaults)
				if err != nil {
					return err
				}
				x.Methods[j].Fn.Body = body
			}
			roots[i] = x
		default:
			body, err := rewriteSugarBody([]Stmt{s}, nil, defaults)
			if err != nil {
				return err
			}
			roots[i] = body[0]
		}
	}
	p.Stmts = roots
	return nil
}
func rewriteSugarExpr(e Expr, names map[string]string, defaults map[string][]Param) Expr {
	if e == nil {
		return nil
	}
	rw := func(e Expr) Expr { return rewriteSugarExpr(e, names, defaults) }
	switch x := e.(type) {
	case Unary:
		x.X = rw(x.X)
		return x
	case Binary:
		x.L = rw(x.L)
		x.R = rw(x.R)
		return x
	case Call:
		if x.Resolved != nil && *x.Resolved != nil {
			x.F = *x.Resolved
			x.Resolved = nil
		}
		x.F = rw(x.F)
		if n, ok := x.F.(Name); ok {
			if name, yes := names[n.S]; yes {
				n.S = name
				x.F = n
			}
			if ps, yes := defaults[n.S]; yes && len(x.Args) < len(ps) {
				for i := len(x.Args); i < len(ps); i++ {
					if ps[i].Default == nil {
						break
					}
					x.Args = append(x.Args, ps[i].Default)
				}
			}
		}
		for i := range x.Args {
			x.Args[i] = rw(x.Args[i])
		}
		return x
	case Field:
		x.X = rw(x.X)
		return x
	case Index:
		x.X = rw(x.X)
		x.I = rw(x.I)
		return x
	case Array:
		for i := range x.Items {
			x.Items[i] = rw(x.Items[i])
		}
		return x
	case MapLit:
		for i := range x.Keys {
			x.Keys[i] = rw(x.Keys[i])
			x.Vals[i] = rw(x.Vals[i])
		}
		return x
	case StructLit:
		for k, v := range x.Fields {
			x.Fields[k] = rw(v)
		}
		return x
	default:
		return e
	}
}
func rewriteSugarBody(ss []Stmt, names map[string]string, defaults map[string][]Param) ([]Stmt, error) {
	var err error
	rw := func(e Expr) Expr { return rewriteSugarExpr(e, names, defaults) }
	block := func(s []Stmt) []Stmt {
		if err != nil {
			return s
		}
		var out []Stmt
		out, err = rewriteSugarBody(s, names, defaults)
		return out
	}
	for i, s := range ss {
		switch x := s.(type) {
		case FnDecl:
			return nil, diag(x.At(), "local functions must be directly inside a free function; nested helpers and method-local functions are not supported")
		case VarDecl:
			x.Value = rw(x.Value)
			ss[i] = x
		case Assign:
			x.Target = rw(x.Target)
			x.Value = rw(x.Value)
			ss[i] = x
		case ExprStmt:
			x.X = rw(x.X)
			ss[i] = x
		case MatchStmt:
			x.Value = rw(x.Value)
			for j := range x.Arms {
				x.Arms[j].Body = block(x.Arms[j].Body)
			}
			ss[i] = x
		case If:
			x.Cond = rw(x.Cond)
			x.Then = block(x.Then)
			x.Else = block(x.Else)
			ss[i] = x
		case While:
			x.Cond = rw(x.Cond)
			x.Body = block(x.Body)
			ss[i] = x
		case For:
			if x.Init != nil {
				b := block([]Stmt{x.Init})
				if err != nil {
					return nil, err
				}
				x.Init = b[0]
			}
			x.Cond = rw(x.Cond)
			if x.Post != nil {
				b := block([]Stmt{x.Post})
				if err != nil {
					return nil, err
				}
				x.Post = b[0]
			}
			x.Body = block(x.Body)
			ss[i] = x
		case Return:
			x.X = rw(x.X)
			ss[i] = x
		case Throw:
			x.Value = rw(x.Value)
			ss[i] = x
		case TryCatch:
			x.Body = block(x.Body)
			x.Handler = block(x.Handler)
			ss[i] = x
		}
		if err != nil {
			return nil, err
		}
	}
	return ss, nil
}
func literalDefault(e Expr) bool {
	switch x := e.(type) {
	case Lit:
		return true
	case Unary:
		if x.Op == "-" {
			if l, ok := x.X.(Lit); ok {
				switch l.V.(type) {
				case int64, float64:
					return true
				}
			}
		}
	}
	return false
}
func reservedLocalName(name string) bool { return strings.HasPrefix(name, localFunctionPrefix) }
