package tj

import (
	"fmt"
	"strings"
)

type sourceGenericMethod struct {
	decl       sourceTemplate
	outerCount int
	visibility string
}

// Method declarations have their own parameter list. Keep their parsed ASTs
// outside the concrete class until an explicitly typed receiver requests an
// instance. Attaching after module loading preserves class access checks.
func (c *templateContext) collectGenericMethods(ts []Token) ([]Token, error) {
	// Most modules have no generic method declaration. Avoid allocating a
	// replacement token stream in that case, even if other sugar was used.
	depth := 0
	found := false
	for i, t := range ts {
		if t.Kind == "INDENT" {
			depth++
		} else if t.Kind == "DEDENT" {
			depth--
		}
		if depth == 1 && t.Kind == "fn" && templateDecl(ts, i) {
			found = true
			break
		}
	}
	if !found {
		return ts, nil
	}
	var out []Token
	depth = 0
	owner := ""
	var outer []string
	for i := 0; i < len(ts); {
		t := ts[i]
		if depth == 0 && t.Kind == "class" && i+1 < len(ts) && ts[i+1].Kind == "IDENT" {
			owner = ts[i+1].Text
			outer = nil
			if i+2 < len(ts) && ts[i+2].Kind == "[" {
				for j := i + 3; j < len(ts) && ts[j].Kind != "]"; j++ {
					if ts[j].Kind == "IDENT" && (j == i+3 || ts[j-1].Kind == ",") {
						outer = append(outer, ts[j].Text)
					}
				}
			}
		}
		if depth == 1 && owner != "" {
			start := i
			vis := "public"
			if t.Kind == "public" || t.Kind == "private" || t.Kind == "protected" {
				vis = t.Kind
				i++
			}
			static := i < len(ts) && ts[i].Kind == "static"
			if static {
				i++
			}
			if templateDecl(ts, i) && ts[i].Kind == "fn" {
				if static || ts[i+1].Text == "init" {
					return nil, diag(t.Pos, "generic methods must be instance methods other than init")
				}
				method := ts[i+1].Text
				j := i + 3
				params := append([]string{}, outer...)
				seen := map[string]bool{}
				for {
					if j >= len(ts) || ts[j].Kind != "IDENT" || seen[ts[j].Text] {
						return nil, diag(t.Pos, "invalid generic method parameter list")
					}
					seen[ts[j].Text] = true
					params = append(params, ts[j].Text)
					j++
					if j < len(ts) && ts[j].Kind == "," {
						j++
						continue
					}
					break
				}
				if j >= len(ts) || ts[j].Kind != "]" {
					return nil, diag(t.Pos, "generic method preview requires unconstrained method parameters")
				}
				header := j + 1
				j = header
				for j < len(ts) && ts[j].Kind != "NEWLINE" {
					j++
				}
				if j+1 >= len(ts) || ts[j+1].Kind != "INDENT" {
					return nil, diag(t.Pos, "generic method requires a body")
				}
				j += 2
				d := 1
				for j < len(ts) && d > 0 {
					if ts[j].Kind == "INDENT" {
						d++
					}
					if ts[j].Kind == "DEDENT" {
						d--
					}
					j++
				}
				if d != 0 {
					return nil, diag(t.Pos, "unterminated generic method")
				}
				body := append([]Token{ts[i], ts[i+1]}, ts[header:j]...)
				decl := bindTemplate(params, body, nil)
				decl.ast = parseTemplateAST(body, params)
				if decl.ast == nil || len(decl.ast.Params) == 0 || decl.ast.Params[0].Name != "self" {
					return nil, diag(t.Pos, "generic method requires a parser-native body and self receiver")
				}
				key := owner + "." + method
				if _, ok := c.methods[key]; ok {
					return nil, diag(t.Pos, "duplicate generic method %s", method)
				}
				c.methods[key] = sourceGenericMethod{decl, len(outer), vis}
				c.methodNames[method] = true
				i = j
				continue
			}
			i = start
		}
		if t.Kind == "INDENT" {
			depth++
		}
		if t.Kind == "DEDENT" {
			depth--
			if depth == 0 {
				owner = ""
				outer = nil
			}
		}
		out = append(out, t)
		i++
	}
	return out, nil
}

func methodTypeApplication(ts []Token, open int) bool {
	depth := 0
	for i := open; i < len(ts); i++ {
		switch ts[i].Kind {
		case "[":
			depth++
		case "]":
			depth--
			if depth == 0 {
				return i+1 < len(ts) && ts[i+1].Kind == "("
			}
		case "NEWLINE", "EOF":
			return false
		}
	}
	return false
}

// Recover the type of a named receiver or a direct constructor expression.
// This is not general expression inference: unknown receivers remain for
// ordinary member resolution rather than guessing from method spelling.
func methodReceiverType(chunk []Token, at int, cursor *inferenceCursor) []Token {
	if at < 0 {
		return nil
	}
	if chunk[at].Kind == "IDENT" && (at == 0 || chunk[at-1].Kind != ".") {
		return cursor.advance(chunk, at)[chunk[at].Text]
	}
	if chunk[at].Kind != ")" {
		return nil
	}
	depth := 1
	j := at - 1
	for ; j >= 0; j-- {
		switch chunk[j].Kind {
		case ")":
			depth++
		case "(":
			depth--
		case "NEWLINE":
			return nil
		}
		if depth == 0 {
			break
		}
	}
	if j < 1 {
		return nil
	}
	end := j
	start := j - 1
	if chunk[start].Kind == "]" {
		depth = 1
		start--
		for ; start >= 0; start-- {
			switch chunk[start].Kind {
			case "]":
				depth++
			case "[":
				depth--
			}
			if depth == 0 {
				break
			}
		}
		start--
	}
	if start < 0 || chunk[start].Kind != "IDENT" || (start > 0 && chunk[start-1].Kind == ".") || inferenceTypeEnd(chunk, start, 0) != end {
		return nil
	}
	return chunk[start:end]
}
func (c *templateContext) methodOwner(typ []Token, name string) bool {
	if len(typ) == 0 || typ[0].Kind != "IDENT" {
		return false
	}
	owner := typ[0].Text
	if shape, ok := c.shapes[owner]; ok {
		owner = shape.Owner
	}
	_, ok := c.methods[owner+"."+name]
	return ok
}
func (c *templateContext) specializeMethod(t Token, chunk []Token, i *int, pending *[][]Token, cursor *inferenceCursor) (string, error) {
	at := *i - 3
	typ := methodReceiverType(chunk, at, cursor)
	if len(typ) == 0 {
		return "", diag(t.Pos, "generic method receiver requires a known type")
	}

	p := 0
	canonical, e := c.arg(typ, &p, pending)
	if e != nil {
		return "", e
	}
	if p != len(typ) || len(canonical) != 1 {
		return "", diag(t.Pos, "generic method requires a class receiver")
	}
	concrete := canonical[0].Text
	owner := concrete
	var args [][]Token
	if shape, ok := c.shapes[concrete]; ok {
		owner = shape.Owner
		args = append(args, c.instanceArgs[concrete]...)
	}
	method, ok := c.methods[owner+"."+t.Text]
	if !ok || len(args) != method.outerCount {
		return "", diag(t.Pos, "no generic method %s on receiver %s", t.Text, owner)
	}
	var key strings.Builder
	if chunk[*i].Kind == "[" {
		*i++
		for j := method.outerCount; j < len(method.decl.params); j++ {
			if j > method.outerCount {
				if *i >= len(chunk) || chunk[*i].Kind != "," {
					return "", diag(t.Pos, "wrong generic method argument count")
				}
				*i++
			}
			arg, err := c.arg(chunk, i, pending)
			if err != nil {
				return "", err
			}
			args = append(args, arg)
		}
		if *i >= len(chunk) || chunk[*i].Kind != "]" {
			return "", diag(t.Pos, "wrong generic method argument count")
		}
		*i++
	} else {
		formal, ok := argumentRanges(method.decl.body, 2)
		actual, yes := argumentRanges(chunk, *i)
		if !ok || !yes || len(formal) != len(actual)+1 {
			return "", diag(t.Pos, "cannot infer generic method arguments")
		}
		slots := map[string]int{}
		inferred := make([][]Token, len(method.decl.params))
		copy(inferred, args)
		for j, p := range method.decl.params {
			slots[p] = j + 1
		}
		env := cursor.advance(chunk, *i-1)
		for j, r := range actual {
			f := formal[j+1]
			if f[1]-f[0] < 3 {
				continue
			}
			evidence, match := inferenceMatch(method.decl.body[f[0]+2:f[1]], inferExpressionType(chunk[r[0]:r[1]], env, 0), slots)
			if !match {
				continue
			}
			for _, ev := range evidence {
				k := 0
				arg, err := c.arg(ev.typ, &k, pending)
				if err != nil {
					return "", err
				}
				if k != len(ev.typ) {
					return "", diag(t.Pos, "incomplete generic method evidence")
				}
				prev := inferred[ev.slot-1]
				if len(prev) > 0 && typeKey(prev) != typeKey(arg) {
					return "", diag(t.Pos, "conflicting generic method inference")
				}
				inferred[ev.slot-1] = arg
			}
		}
		for j := method.outerCount; j < len(inferred); j++ {
			if len(inferred[j]) == 0 {
				return "", diag(t.Pos, "cannot infer generic method parameter %s", method.decl.params[j])
			}
		}
		args = inferred
	}
	for j := method.outerCount; j < len(args); j++ {
		fmt.Fprintf(&key, "_%x", typeKey(args[j]))
	}

	name := fmt.Sprintf("__tj_local_method_%d_%s%s", len(t.Text), t.Text, key.String())
	instance := concrete + "." + name
	if c.instances[instance] {
		return name, nil
	}
	if len(c.instances) >= 256 {
		return "", diag(t.Pos, "generic specialization limit (256) exceeded")
	}
	f, yes := c.specializeAST(method.decl, name, args)
	if !yes {
		return "", diag(t.Pos, "generic method requires AST-compatible type arguments and body")
	}
	f.Params[0].Type = concrete
	c.instances[instance] = true
	c.methodPending[concrete] = append(c.methodPending[concrete], ClassMethod{Fn: f, Visibility: method.visibility})
	// Independently validate every method argument, even when it is unused.
	witnessName := fmt.Sprintf("__tj_local_method_args_%x", instance)
	witness := []Token{{"struct", "struct", t.Pos}, {"IDENT", witnessName, t.Pos}, {":", ":", t.Pos}, {"NEWLINE", "", t.Pos}, {"INDENT", "", t.Pos}}
	for j := method.outerCount; j < len(args); j++ {
		witness = append(witness, Token{"IDENT", fmt.Sprintf("arg%d", j), t.Pos}, Token{":", ":", t.Pos})
		witness = append(witness, args[j]...)
		witness = append(witness, Token{"NEWLINE", "", t.Pos})
	}
	witness = append(witness, Token{"DEDENT", "", t.Pos})
	*pending = append(*pending, witness)
	return name, nil
}
func (c *templateContext) attachGenericMethods(p *Program) error {
	attached := map[string]bool{}
	for i, s := range p.Stmts {
		if cl, ok := s.(ClassDecl); ok && len(c.methodPending[cl.Name]) > 0 {
			cl.Methods = append(cl.Methods, c.methodPending[cl.Name]...)
			p.Stmts[i] = cl
			attached[cl.Name] = true
		}
	}
	for owner := range c.methodPending {
		if !attached[owner] {
			return fmt.Errorf("generic method receiver class %s not found", owner)
		}
	}
	return nil
}
