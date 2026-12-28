package tj

import (
	"fmt"
	"strings"
)

// Explicit source templates are specialized before ordinary AST construction.
// A loader-owned registry gives imports one nominal specialization per type list.
type sourceTemplate struct {
	params      []string
	body        []Token
	constraints []string
	// 1-based parameter slots, bound once within this declaration.
	refs         []int
	calls        []string
	ast          *FnDecl
	aggregate    Stmt
	collision    bool
	dependencies []templateASTApplication
}
type templateContext struct {
	defs          map[string]sourceTemplate
	instances     map[string]bool
	astPending    []Stmt
	shapes        map[string]sourceInstanceDescriptor
	methods       map[string]sourceGenericMethod
	methodNames   map[string]bool
	methodPending map[string][]ClassMethod
	instanceArgs  map[string][][]Token
}

func newTemplateContext() *templateContext {
	return &templateContext{defs: map[string]sourceTemplate{}, instances: map[string]bool{}, shapes: map[string]sourceInstanceDescriptor{}, methods: map[string]sourceGenericMethod{}, methodNames: map[string]bool{}, methodPending: map[string][]ClassMethod{}, instanceArgs: map[string][][]Token{}}
}
func templateDecl(ts []Token, i int) bool {
	return i+2 < len(ts) && (ts[i].Kind == "fn" || ts[i].Kind == "struct" || ts[i].Kind == "enum" || ts[i].Kind == "class" || ts[i].Kind == "interface") && ts[i+1].Kind == "IDENT" && ts[i+2].Kind == "["
}

// Until templates use a typed AST, prohibit ambiguous value bindings/labels
// which otherwise get rewritten as types. Qualified member names are not types.
// A field label inside a literal is not a type reference. Preserve it even
// when its spelling is the same as a template parameter. Declaration field
// names are still subject to the existing conservative collision rule.
func templateLiteralLabel(ts []Token, i int) bool {
	if i < 1 || i+1 >= len(ts) || ts[i+1].Kind != ":" || (ts[i-1].Kind != "{" && ts[i-1].Kind != ",") {
		return false
	}
	depth := 0
	for j := i - 1; j >= 0; j-- {
		switch ts[j].Kind {
		case "}", "]", ")":
			depth++
		case "{", "[", "(":
			if depth > 0 {
				depth--
				continue
			}
			return ts[j].Kind == "{" && j > 0 && (ts[j-1].Kind == "IDENT" || ts[j-1].Kind == "]")
		case "NEWLINE", "INDENT", "DEDENT":
			if depth == 0 {
				return false
			}
		}
	}
	return false
}

func bindTemplate(params []string, body []Token, constraints []string) sourceTemplate {
	slots := make(map[string]int, len(params))
	for i, p := range params {
		slots[p] = i + 1
	}
	refs := make([]int, len(body))
	var calls []string
	for i := 2; i < len(body); i++ {
		if body[i].Kind == "IDENT" && body[i-1].Kind != "." {
			if slot := slots[body[i].Text]; slot > 0 && !templateLiteralLabel(body, i) {
				refs[i] = slot
			}
			if i+1 < len(body) && body[i+1].Kind == "(" {
				calls = append(calls, body[i].Text)
			}
		}
	}
	return sourceTemplate{params: params, body: body, constraints: constraints, refs: refs, calls: calls}
}

func templateBindingCollision(ts []Token, i int) bool {
	if templateLiteralLabel(ts, i) {
		return false
	}
	prev, next := ts[i-1].Kind, ts[i+1].Kind
	// Tuple targets now survive to the parser. Preserve the legacy rejection
	// of ambiguous type-parameter/value bindings in every tuple position.
	if prev == "," {
		start := i
		for start >= 2 && ts[start-1].Kind == "," && ts[start-2].Kind == "IDENT" {
			start -= 2
		}
		if start > 0 && (ts[start-1].Kind == "let" || ts[start-1].Kind == "var") {
			if end, n := tupleTargets(ts, start); n > 0 && i < end {
				return true
			}
		}
	}
	switch prev {
	case "let", "var", "for", "catch", "fn":
		return true
	}
	if next == ":=" {
		return true
	}
	if next == ":" {
		switch prev {
		case "NEWLINE", "INDENT", "DEDENT", "(", ",", "{":
			return true
		}
	}
	return false
}

func (c *templateContext) collect(ts []Token) ([]Token, error) {
	out := make([]Token, 0, len(ts))
	depth := 0
	for i := 0; i < len(ts); {
		t := ts[i]
		if t.Kind == "INDENT" {
			depth++
		}
		if t.Kind == "DEDENT" {
			depth--
		}
		if depth != 0 || !templateDecl(ts, i) {
			out = append(out, t)
			i++
			continue
		}
		name := ts[i+1].Text
		j := i + 3
		var params, constraints []string
		seen := map[string]bool{}
		if name == "Tuple" || name == "Callable" || name == "fnref" || name == "bind" || name == "Result" || name == "Option" || name == "int" || name == "int64" || name == "float" || name == "float64" || name == "bool" || name == "string" || name == "bytes" || name == "bytearray" || name == "map" || name == "any" || name == "void" {
			return nil, diag(t.Pos, "reserved generic template name %s", name)
		}
		if _, ok := c.defs[name]; ok {
			return nil, diag(t.Pos, "duplicate generic template %s", name)
		}
		for {
			if j >= len(ts) || ts[j].Kind != "IDENT" {
				return nil, diag(t.Pos, "expected generic parameter")
			}
			p := ts[j].Text
			if seen[p] {
				return nil, diag(ts[j].Pos, "duplicate generic parameter")
			}
			seen[p] = true
			params = append(params, p)
			j++
			constraint := ""
			if j < len(ts) && ts[j].Kind == ":" {
				j++
				if j >= len(ts) || ts[j].Kind != "IDENT" {
					return nil, diag(t.Pos, "expected interface constraint name")
				}
				constraint = ts[j].Text
				j++
				for j < len(ts) && ts[j].Kind == "&" {
					j++
					if j >= len(ts) || ts[j].Kind != "IDENT" {
						return nil, diag(t.Pos, "expected interface constraint name after &")
					}
					for _, c := range strings.Split(constraint, "&") {
						if c == ts[j].Text {
							return nil, diag(ts[j].Pos, "duplicate interface constraint")
						}
					}
					constraint += "&" + ts[j].Text
					j++
				}
			}
			constraints = append(constraints, constraint)
			if j < len(ts) && ts[j].Kind == "," {
				j++
				continue
			}
			break
		}
		if j >= len(ts) || ts[j].Kind != "]" {
			return nil, diag(t.Pos, "expected ] after generic parameters")
		}
		j++
		start := j
		for j < len(ts) && ts[j].Kind != "NEWLINE" {
			j++
		}
		if j+1 >= len(ts) || ts[j+1].Kind != "INDENT" {
			return nil, diag(t.Pos, "generic template requires an indented body")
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
			return nil, diag(t.Pos, "unterminated generic template")
		}
		collision := false
		for k := start; k+1 < j; k++ {
			if ts[k].Kind == "IDENT" && seen[ts[k].Text] && templateBindingCollision(ts, k) {
				collision = true
			}
		}
		body := append([]Token{ts[i], ts[i+1]}, ts[start:j]...)
		decl := bindTemplate(params, body, constraints)
		astBody, deps := c.astApplications(body, params)
		decl.ast = parseTemplateAST(astBody, params)
		if !collision {
			decl.aggregate = parseTemplateAggregate(astBody, params)
		}
		if decl.ast != nil || decl.aggregate != nil {
			decl.dependencies = deps
		}
		decl.collision = collision
		if collision && decl.ast == nil {
			return nil, diag(t.Pos, "generic parameter cannot also name a value binding or field in a token-specialized declaration")
		}
		c.defs[name] = decl
		for n, constraint := range constraints {
			if constraint != "" {
				// Validate the declaration's constraint even if never specialized.
				for k, iface := range strings.Split(constraint, "&") {
					typ := []Token{{"IDENT", iface, t.Pos}}
					out = append(out, constraintWitness(t, fmt.Sprintf("decl_%d_%s_%d_%d", len(name), name, n, k), typ, iface)...)
				}
			}
		}
		i = j
	}
	return out, nil
}

// Parse a concrete type argument, recursively expanding template references.
// Canonical tokens also make aliases and nullable spelling share identity.
func (c *templateContext) arg(ts []Token, i *int, pending *[][]Token) ([]Token, error) {
	if *i >= len(ts) {
		return nil, fmt.Errorf("incomplete type argument")
	}
	t := ts[*i]
	*i++
	var out []Token
	need := func(k string) (Token, error) {
		if *i >= len(ts) || ts[*i].Kind != k {
			return Token{}, diag(t.Pos, "expected %s in template argument", k)
		}
		v := ts[*i]
		*i++
		return v, nil
	}
	if t.Kind == "[" {
		r, e := need("]")
		if e != nil {
			return nil, e
		}
		a, e := c.arg(ts, i, pending)
		if e != nil {
			return nil, e
		}
		return append([]Token{t, r}, a...), nil
	}
	if t.Kind != "IDENT" || t.Text == "void" {
		return nil, diag(t.Pos, "expected non-void type argument")
	}
	if t.Text == "int64" {
		t.Text = "int"
	}
	if t.Text == "float" {
		t.Text = "float64"
	}
	if t.Text == "map" {
		l, e := need("[")
		if e != nil {
			return nil, e
		}
		k, e := c.arg(ts, i, pending)
		if e != nil {
			return nil, e
		}
		r, e := need("]")
		if e != nil {
			return nil, e
		}
		v, e := c.arg(ts, i, pending)
		if e != nil {
			return nil, e
		}
		return append(append(append([]Token{t, l}, k...), r), v...), nil
	}
	if _, ok := c.defs[t.Text]; ok {
		n, e := c.instantiate(t, ts, i, pending)
		if e != nil {
			return nil, e
		}
		t.Text = n
		out = []Token{t}
	} else if t.Text == "Option" || t.Text == "Result" {
		l, e := need("[")
		if e != nil {
			return nil, e
		}
		a, e := c.arg(ts, i, pending)
		if e != nil {
			return nil, e
		}
		out = append([]Token{t, l}, a...)
		if t.Text == "Result" {
			comma, e := need(",")
			if e != nil {
				return nil, e
			}
			b, e := c.arg(ts, i, pending)
			if e != nil {
				return nil, e
			}
			out = append(append(out, comma), b...)
		}
		r, e := need("]")
		if e != nil {
			return nil, e
		}
		out = append(out, r)
	} else {
		out = []Token{t}
	}
	for *i < len(ts) && ts[*i].Kind == "?" {
		*i++
		out = append(append([]Token{{"IDENT", "Option", t.Pos}, {"[", "[", t.Pos}}, out...), Token{"]", "]", t.Pos})
	}
	return out, nil
}
func (c *templateContext) instantiate(t Token, ts []Token, i *int, pending *[][]Token) (string, error) {
	d := c.defs[t.Text]
	if *i >= len(ts) || ts[*i].Kind != "[" {
		return "", diag(t.Pos, "expected explicit generic arguments")
	}
	*i++
	args := make([][]Token, len(d.params))
	var key strings.Builder
	for j := range d.params {
		if j > 0 {
			if *i >= len(ts) || ts[*i].Kind != "," {
				return "", diag(t.Pos, "wrong generic argument count")
			}
			*i++
		}
		a, e := c.arg(ts, i, pending)
		if e != nil {
			return "", e
		}
		args[j] = a
		key.WriteByte('_')
		var s strings.Builder
		for _, v := range a {
			s.WriteString(v.Text)
		}
		fmt.Fprintf(&key, "%x", s.String())
	}
	if *i >= len(ts) || ts[*i].Kind != "]" {
		return "", diag(t.Pos, "wrong generic argument count")
	}
	*i++
	name := fmt.Sprintf("__tj_local_template_%d_%s%s", len(t.Text), t.Text, key.String())
	if !c.instances[name] {
		if len(c.instances) >= 256 {
			return "", diag(t.Pos, "generic specialization limit (256) exceeded")
		}
		c.instances[name] = true
		if d.body[0].Kind != "fn" {
			kind := sourceGenericInstance
			if t.Text == "Callable" || strings.HasPrefix(t.Text, "__tj_local_callable_type_") {
				kind = sourceCallable
			}
			if t.Text == "Tuple" || strings.HasPrefix(t.Text, "__tj_local_tuple_type_") {
				kind = sourceTuple
			}
			shape := sourceInstanceDescriptor{Kind: kind, Owner: t.Text}
			for _, arg := range args {
				typ, ok := c.canonicalTemplateType(arg, t.Pos)
				if !ok {
					typ = typeKey(arg)
				}
				shape.Arguments = append(shape.Arguments, typ)
			}
			if kind == sourceCallable && strings.HasSuffix(t.Text, "_void") && len(shape.Arguments) > 0 {
				shape.Arguments[len(shape.Arguments)-1] = "void"
			}
			c.shapes[name] = shape
			c.instanceArgs[name] = args
		}
		bindings, err := c.resolveASTApplications(d, args, pending)
		if err != nil {
			return "", err
		}
		if aggregate, ok := c.specializeAggregate(d, name, args, bindings); ok {
			c.astPending = append(c.astPending, aggregate)
		} else if f, ok := c.specializeAST(d, name, args, bindings); ok {
			c.astPending = append(c.astPending, f)
		} else {
			if d.collision {
				return "", diag(t.Pos, "generic parameter shadowing requires AST specialization")
			}
			body := append([]Token(nil), d.body[:2]...)
			body[1].Text = name
			for k, v := range d.body[2:] {
				if slot := d.refs[k+2]; slot > 0 {
					body = append(body, args[slot-1]...)
				} else {
					body = append(body, v)
				}
			}
			*pending = append(*pending, body)
		}
		// Validate even unused type arguments with a synthetic field declaration.
		witness := []Token{{"struct", "struct", t.Pos}, {"IDENT", name + "_arguments", t.Pos}, {":", ":", t.Pos}, {"NEWLINE", "", t.Pos}, {"INDENT", "", t.Pos}}
		for j := range d.params {
			witness = append(witness, Token{"IDENT", fmt.Sprintf("arg%d", j), t.Pos}, Token{":", ":", t.Pos})
			witness = append(witness, args[j]...)
			witness = append(witness, Token{"NEWLINE", "", t.Pos})
		}
		witness = append(witness, Token{"DEDENT", "", t.Pos})
		*pending = append(*pending, witness)
		for j, constraint := range d.constraints {
			if constraint != "" {
				for k, iface := range strings.Split(constraint, "&") {
					*pending = append(*pending, constraintWitness(t, fmt.Sprintf("inst_%d_%s_%d_%d", len(name), name, j, k), args[j], iface))
				}
			}
		}
	}
	return name, nil
}

// Constraint witnesses use normal checked nominal interface assignment, not
// structural guessing or runtime casts. The checker also verifies the target
// really is an interface, even for an unused template declaration.
func constraintWitness(t Token, name string, typ []Token, constraint string) []Token {
	makeToken := func(kind, text string) Token { return Token{kind, text, t.Pos} }
	out := []Token{makeToken("fn", "fn"), makeToken("IDENT", "__tj_local_constraint_"+name), makeToken("(", "("), makeToken("IDENT", "value"), makeToken(":", ":")}
	out = append(out, typ...)
	return append(out, makeToken(")", ")"), makeToken("->", "->"), makeToken("IDENT", constraint), makeToken(":", ":"), makeToken("NEWLINE", ""), makeToken("INDENT", ""), makeToken("return", "return"), makeToken("IDENT", "value"), makeToken("NEWLINE", ""), makeToken("DEDENT", ""))
}
func (c *templateContext) expand(ts []Token) ([]Token, error) {
	ts, e := namespaceTokens(ts)
	if e != nil {
		return nil, e
	}
	ts, e = lambdaTokens(ts)
	if e != nil {
		return nil, e
	}
	ts, e = c.callableTypes(ts)
	if e != nil {
		return nil, e
	}
	ts, e = c.tupleSugar(ts)
	if e != nil {
		return nil, e
	}
	ts, e = c.collectGenericMethods(ts)
	if e != nil {
		return nil, e
	}
	src, e := c.collect(ts)
	if e != nil {
		return nil, e
	}
	if len(c.defs) == 0 && len(c.methods) == 0 {
		return src, nil
	}
	var out []Token
	var pending [][]Token
	// Process specializations as a deterministic FIFO, including recursive references.
	scan := func(chunk []Token) error {
		cursor := &inferenceCursor{}
		for i := 0; i < len(chunk); {
			t := chunk[i]
			i++
			if t.Kind == "EOF" {
				continue
			}
			if t.Kind == "IDENT" && i < len(chunk) && chunk[i].Kind == "[" {
				if i >= 3 && chunk[i-2].Kind == "." && c.methodNames[t.Text] && methodTypeApplication(chunk, i) {
					n, e := c.specializeMethod(t, chunk, &i, &pending, cursor)
					if e != nil {
						return e
					}
					t.Text = n
					out = append(out, t)
					continue
				}
				if t.Text == "fnref" || t.Text == "bind" {
					v, e := c.callable(t, chunk, &i, &pending)
					if e != nil {
						return e
					}
					out = append(out, v...)
					continue
				}

				if _, ok := c.defs[t.Text]; ok {
					n, e := c.instantiate(t, chunk, &i, &pending)
					if e != nil {
						return e
					}
					t.Text = n
				}
			}
			if t.Kind == "IDENT" && i >= 3 && i < len(chunk) && chunk[i].Kind == "(" && chunk[i-2].Kind == "." && c.methodNames[t.Text] && c.methodOwner(methodReceiverType(chunk, i-3, cursor), t.Text) {
				n, e := c.specializeMethod(t, chunk, &i, &pending, cursor)
				if e != nil {
					return e
				}
				t.Text = n
			}
			if t.Kind == "IDENT" && i < len(chunk) && chunk[i].Kind == "(" && (i < 2 || chunk[i-2].Kind != "." && chunk[i-2].Kind != "fn") {
				if d, ok := c.defs[t.Text]; ok && d.body[0].Kind == "fn" {
					n, e := c.infer(t, chunk, i, &pending, cursor.advance(chunk, i-1))
					if e != nil {
						return e
					}
					t.Text = n
				}
			}
			out = append(out, t)
		}
		return nil
	}
	if e = scan(src); e != nil {
		return nil, e
	}
	for i := 0; i < len(pending); i++ {
		if e = scan(pending[i]); e != nil {
			return nil, e
		}
	}
	out = append(out, ts[len(ts)-1])
	return out, nil
}
