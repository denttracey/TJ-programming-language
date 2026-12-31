package tj

import (
	"fmt"
)

const propagationFormError = "postfix ? requires let/var name = expression? in a function returning Result or Option"

// A parser-owned statement, expanded into checked AST nodes at the lexical
// block boundary, before finally lowering sees the inserted early return.
// The original binding remains in its original scope; no continuation copies.
type propagationStmt struct {
	base
	lowered []Stmt
}

func (propagationStmt) stmt() {}

// Collect direct same-module return signatures only on demand. Types have
// already completed template specialization. Parse the declared return type
// with independent cursor and declaration state.
func (p *Parser) propagationSubject(value Expr) string {
	call, ok := value.(Call)
	if !ok {
		return p.returnType
	}
	name, ok := call.F.(Name)
	if !ok {
		return p.returnType
	}
	if p.propagationReturns == nil {
		p.propagationReturns = map[string]string{}
		depth := 0
		for i, t := range p.ts {
			if t.Kind == "INDENT" {
				depth++
			} else if t.Kind == "DEDENT" {
				depth--
			}
			if depth != 0 || t.Kind != "fn" || i+2 >= len(p.ts) || p.ts[i+2].Kind != "(" {
				continue
			}
			for j := i + 3; j+3 < len(p.ts) && p.ts[j].Kind != "NEWLINE"; j++ {
				if p.ts[j].Kind == "->" {
					ret := Parser{ts: p.ts, i: j + 1}
					if typ, err := ret.typeName(); err == nil && ret.check(":") && ret.i+1 < len(p.ts) && p.ts[ret.i+1].Kind == "NEWLINE" {
						p.propagationReturns[p.ts[i+1].Text] = typ
					}
					break
				}
			}
		}
	}
	if t := p.propagationReturns[name.S]; t != "" {
		return t
	}
	return p.returnType
}
func (p *Parser) parsePropagation(v VarDecl) (Stmt, error) {
	b := v.base
	rk, owner, retArgs := sourceInstance(p.returnType)
	if v.Type != "" || v.Value == nil || rk != sourceSum {
		return nil, diag(v.At(), propagationFormError)
	}
	subjectType := p.propagationSubject(v.Value)
	sk, subjectOwner, args := sourceInstance(subjectType)
	if sk != sourceSum || owner != subjectOwner {
		return nil, diag(v.At(), "propagation requires matching Result or Option kinds")
	}
	pool := sourceTypePool{}
	if owner == "Result" && pool.intern(args[1]) != pool.intern(retArgs[1]) {
		return nil, diag(v.At(), "propagation requires matching error types")
	}
	prefix := fmt.Sprintf("__tj_local_prop_%d_%d", b.P.Line, b.P.Col)
	name := func(s string) Name { return Name{b, prefix + s, new(int)} }
	tmp, checked := name("_subject"), name("_checked")
	cast := func(x Expr, t string) Expr { return Call{b, Name{b, "asType", new(int)}, []Expr{x, Lit{b, t}}, nil} }
	decl := func(n Name, t string, x Expr) Stmt { return VarDecl{b, n.S, t, x, false, new(int)} }
	tag := func(op string, n int64) Expr { return Binary{b, op, Field{b, checked, enumTag}, Lit{b, n}} }
	payload := func(variant, field string) Expr {
		return Field{b, cast(Field{b, checked, enumPayload}, enumVariantName(subjectType, variant, "payload")), field}
	}
	failure, success := "Err", "Ok"
	var failureArgs []Expr
	if owner == "Option" {
		failure, success = "None", "Some"
	} else {
		failureArgs = []Expr{payload("Err", "error")}
	}
	failureValue := Call{b, Name{b, enumVariantName(p.returnType, failure, "make"), new(int)}, failureArgs, nil}
	value := v.Value
	v.Value = payload(success, "value")
	return propagationStmt{b, []Stmt{
		decl(tmp, subjectType, value), decl(checked, subjectType, cast(tmp, subjectType)),
		If{b, tag("==", 1), []Stmt{Return{b, failureValue}}, nil},
		If{b, tag("!=", 0), []Stmt{throwCheckedError(b, "InvalidEnum", "invalid enum tag")}, nil}, v,
	}}, nil
}
