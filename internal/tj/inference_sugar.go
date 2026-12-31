package tj

import "strings"

// Infer from direct template-parameter positions with literals or typed local names.
// Other argument expressions are left to the normal checker, never guessed.
// The specialization must be uniquely determined by the supplied evidence.
func argumentRanges(ts []Token, open int) ([][2]int, bool) {
	var ranges [][2]int
	start, depth := open+1, 0
	for j := start; j < len(ts); j++ {
		k := ts[j].Kind
		if k == ")" && depth == 0 {
			if j != start {
				ranges = append(ranges, [2]int{start, j})
			}
			return ranges, true
		}
		if k == "," && depth == 0 {
			if j == start {
				return nil, false
			}
			ranges = append(ranges, [2]int{start, j})
			start = j + 1
			continue
		}
		if k == "(" || k == "[" || k == "{" {
			depth++
		}
		if k == ")" || k == "]" || k == "}" {
			depth--
			if depth < 0 {
				return nil, false
			}
		}
		if k == "NEWLINE" || k == "EOF" {
			return nil, false
		}
	}
	return nil, false
}

// A deliberately small expression subset: flat numeric literal arithmetic.
// The ordinary checker still validates the full expression and overloads.
func literalInference(ts []Token) string {
	if len(ts) > 2 {
		result := "int"
		i := 0
		for i < len(ts) {
			start := i
			if ts[i].Kind == "-" {
				i++
			}
			if i >= len(ts) || ts[i].Kind != "NUMBER" {
				return ""
			}
			i++
			if literalInference(ts[start:i]) == "float64" {
				result = "float64"
			}
			if i == len(ts) {
				return result
			}
			switch ts[i].Kind {
			case "+", "-", "*", "/", "%":
			default:
				return ""
			}
			i++
			if i == len(ts) {
				return ""
			}
		}
		return ""
	}
	if len(ts) == 2 && ts[0].Kind == "-" && ts[1].Kind == "NUMBER" {
		ts = ts[1:]
	}
	if len(ts) != 1 {
		return ""
	}
	switch ts[0].Kind {
	case "NUMBER":
		if strings.ContainsAny(ts[0].Text, ".eE") {
			return "float64"
		}
		return "int"
	case "STRING", "FSTRING":
		return "string"
	case "true", "false":
		return "bool"
	}
	return ""
}

// Direct body scope only; do not infer through shadowing in nested blocks.
// Method scope is independent of lambda capture scope. A receiver parameter
// is untyped in source; other parameters supply normal inference evidence.
func inferenceMethodEnv(line []Token) (string, map[string][]Token) {
	if len(line) < 5 || line[0].Kind != "fn" || line[2].Kind != "(" || line[3].Text != "self" {
		return "", map[string][]Token{}
	}
	if line[4].Kind == "," {
		adjusted := append(append([]Token{}, line[:3]...), line[5:]...)
		return lambdaFunctionEnv(adjusted)
	}
	if line[4].Kind == ")" {
		return line[1].Text, map[string][]Token{}
	}
	return "", map[string][]Token{}
}

// Inference cursor advances through completed source lines once per chunk.
type inferenceCursor struct {
	index, depth int
	owner        string
	inClass      bool
	env          map[string][]Token
	stack        []map[string][]Token
	last         []Token
	matches      []bool
}

func (c *inferenceCursor) advance(ts []Token, at int) map[string][]Token {
	if c.env == nil {
		c.env = map[string][]Token{}
	}
	for c.index < at {
		switch ts[c.index].Kind {
		case "INDENT":
			c.stack = append(c.stack, c.env)
			c.matches = append(c.matches, len(c.last) > 0 && c.last[0].Kind == "match")
			if c.depth > 0 && !(c.inClass && c.depth == 1 && len(c.last) > 0 && c.last[0].Kind == "fn") {
				c.env = lambdaChildEnv(c.env, c.last, c.depth > 1 && c.matches[len(c.matches)-2])
			}
			c.depth++
			c.index++
			continue
		case "DEDENT":
			c.depth--
			c.env = c.stack[len(c.stack)-1]
			c.stack = c.stack[:len(c.stack)-1]
			c.matches = c.matches[:len(c.matches)-1]
			c.index++
			continue
		}
		end := c.index
		for end < at && ts[end].Kind != "NEWLINE" && ts[end].Kind != "EOF" {
			end++
		}
		if end == at {
			break
		}
		line := ts[c.index:end]
		if c.depth == 0 {
			c.owner, c.env = lambdaFunctionEnv(line)
			c.inClass = len(line) > 0 && line[0].Kind == "class"
		} else if c.inClass && c.depth == 1 && len(line) > 0 && line[0].Kind == "fn" {
			c.owner, c.env = inferenceMethodEnv(line)
		}
		if c.depth > 0 && c.owner != "" {
			lambdaBinding(line, c.env)
		}
		c.last = line
		c.index = end + 1
	}
	if c.depth > 0 && c.owner != "" {
		return c.env
	}
	return nil
}
func inferenceScope(ts []Token, at int) map[string][]Token {
	return (&inferenceCursor{}).advance(ts, at)
}

func inferExpressionType(expr []Token, env map[string][]Token, level int) []Token {
	if len(expr) == 0 || level > 32 {
		return nil
	}
	if lit := literalInference(expr); lit != "" {
		return []Token{{"IDENT", lit, expr[0].Pos}}
	}
	if len(expr) == 1 && expr[0].Kind == "IDENT" {
		return env[expr[0].Text]
	}
	if expr[0].Kind == "(" {
		if r, ok := argumentRanges(expr, 0); ok && len(r) == 1 && r[0][1] == len(expr)-1 {
			return inferExpressionType(expr[1:len(expr)-1], env, level+1)
		}
	}
	if end := inferenceTypeEnd(expr, 0, 0); end > 0 && end < len(expr) && expr[end].Kind == "{" && expr[len(expr)-1].Kind == "}" {
		return expr[:end]
	}
	if len(expr) > 2 && expr[len(expr)-1].Kind == "]" {
		depth, open := 0, -1
		for i := len(expr) - 1; i >= 0; i-- {
			switch expr[i].Kind {
			case "]":
				depth++
			case "[":
				depth--
				if depth == 0 {
					open = i
				}
			}
			if open >= 0 {
				break
			}
		}
		if open <= 0 || open == len(expr)-2 {
			return nil
		}
		typ := inferExpressionType(expr[:open], env, level+1)
		if len(typ) > 2 && typ[0].Kind == "[" && typ[1].Kind == "]" {
			return typ[2:]
		}
		if len(typ) > 3 && typ[0].Text == "map" && typ[1].Kind == "[" {
			end := inferenceTypeEnd(typ, 2, 0)
			if end > 0 && end+1 < len(typ) && typ[end].Kind == "]" {
				return typ[end+1:]
			}
		}
		if len(typ) == 1 {
			switch typ[0].Text {
			case "string":
				return typ
			case "bytes", "bytearray":
				return []Token{{"IDENT", "int", expr[0].Pos}}
			}
		}
	}
	return checkedScalarEvidence(expr, env)
}

// The speculative checker is isolated from the real program. Only scalar
// expressions and scalar lexical bindings are admitted here; declarations,
// generic calls and nominal member lookup still require the main checker.
func checkedScalarEvidence(expr []Token, env map[string][]Token) []Token {
	if len(expr) == 0 || len(expr) > 128 {
		return nil
	}
	c := checker{}
	c.push()
	for _, t := range expr {
		switch t.Kind {
		case "IDENT":
			typ := typeKey(env[t.Text])
			switch typ {
			case "int64":
				typ = "int"
			case "float":
				typ = "float64"
			case "int", "float64", "bool", "string":
			default:
				return nil
			}
			if _, ok := c.find(t.Text); !ok {
				_ = c.declare(t.Text, typ, t.Pos, false)
			}
		case "NUMBER", "STRING", "true", "false", "(", ")", "+", "-", "*", "/", "%", "!", "==", "!=", "<", "<=", ">", ">=", "&&", "||", "&", "|", "^", "~", "<<", ">>":
		default:
			return nil
		}
	}
	// Reject call syntax: this checker has no collected function signatures.
	for j := 1; j < len(expr); j++ {
		if expr[j].Kind == "(" && (expr[j-1].Kind == "IDENT" || expr[j-1].Kind == ")") {
			return nil
		}
	}
	tokens := append(append([]Token{}, expr...), Token{"EOF", "", expr[0].Pos})
	p := Parser{ts: tokens}
	x, err := p.expression(0)
	if err != nil || p.peek().Kind != "EOF" {
		return nil
	}
	typ, err := c.expr(x)
	if err != nil {
		return nil
	}
	return []Token{{"IDENT", typ, expr[0].Pos}}
}

// Only whole-call contexts are evidence. In particular, the expected type
// of an enclosing expression or a call argument is not the call's result type.
func inferenceExpected(ts []Token, open int, actual [][2]int, env map[string][]Token) []Token {
	close := open + 1
	if len(actual) > 0 {
		close = actual[len(actual)-1][1]
	}
	if close+1 >= len(ts) || ts[close].Kind != ")" || (ts[close+1].Kind != "NEWLINE" && ts[close+1].Kind != "EOF") {
		return nil
	}
	start := open - 1
	for start > 0 && ts[start-1].Kind != "NEWLINE" && ts[start-1].Kind != "INDENT" && ts[start-1].Kind != "DEDENT" {
		start--
	}
	prefix := ts[start : open-1]
	if len(prefix) >= 5 && (prefix[0].Kind == "let" || prefix[0].Kind == "var") && prefix[1].Kind == "IDENT" && prefix[2].Kind == ":" && prefix[len(prefix)-1].Kind == "=" {
		if inferenceTypeEnd(prefix, 3, 0) == len(prefix)-1 {
			return prefix[3 : len(prefix)-1]
		}
	}
	if len(prefix) == 2 && prefix[0].Kind == "IDENT" && prefix[1].Kind == "=" {
		return env[prefix[0].Text]
	}
	if len(prefix) != 1 || prefix[0].Kind != "return" {
		return nil
	}
	// Walk backwards through balanced indentation to the enclosing function.
	depth := 0
	for j := start - 1; j >= 0; j-- {
		switch ts[j].Kind {
		case "DEDENT":
			depth++
		case "INDENT":
			depth--
		}
		if ts[j].Kind != "fn" || depth >= 0 || (j > 0 && ts[j-1].Kind != "INDENT" && ts[j-1].Kind != "NEWLINE" && ts[j-1].Kind != "DEDENT") {
			continue
		}
		for k := j + 1; k < len(ts) && ts[k].Kind != "NEWLINE"; k++ {
			if ts[k].Kind == "->" {
				end := inferenceTypeEnd(ts, k+1, 0)
				if end > k+1 && end < len(ts) && ts[end].Kind == ":" {
					return ts[k+1 : end]
				}
			}
		}
		return nil
	}
	return nil
}

func inferenceReturn(body []Token) []Token {
	// The return arrow follows the outer parameter list, not a default value.
	depth := 0
	for i := 2; i < len(body) && body[i].Kind != "NEWLINE"; i++ {
		switch body[i].Kind {
		case "(":
			depth++
		case ")":
			depth--
		}
		if depth == 0 && body[i].Kind == "->" {
			end := inferenceTypeEnd(body, i+1, 0)
			if end > i+1 && end < len(body) && body[end].Kind == ":" {
				return body[i+1 : end]
			}
		}
	}
	return nil
}

func typeKey(ts []Token) string {
	var s strings.Builder
	for _, v := range ts {
		s.WriteString(v.Text)
	}
	return s.String()
}
func (c *templateContext) infer(t Token, ts []Token, open int, pending *[][]Token, scope map[string][]Token) (string, error) {
	d := c.defs[t.Text]
	formal, ok := argumentRanges(d.body, 2)
	actual, yes := argumentRanges(ts, open)
	if !ok || !yes || len(formal) != len(actual) {
		return "", diag(t.Pos, "cannot infer generic arguments for %s; use explicit type arguments", t.Text)
	}
	inferred := make([][]Token, len(d.params))
	params := map[string]int{}
	for i, p := range d.params {
		params[p] = i + 1
	}
	merge := func(formal, typ []Token, context bool) error {
		evidence, matches := inferenceMatch(formal, typ, params)
		if !matches {
			return nil
		}
		// Argument evidence wins over contextual widening; the final checker
		// still validates the complete assignment or return.
		fixed := make([]bool, len(inferred))
		if context {
			for i, v := range inferred {
				fixed[i] = len(v) > 0
			}
		}
		for _, item := range evidence {
			if fixed[item.slot-1] {
				continue
			}
			k := 0
			canon, e := c.arg(item.typ, &k, pending)
			if e != nil {
				return e
			}
			if k != len(item.typ) {
				return diag(t.Pos, "cannot infer complete type for %s", d.params[item.slot-1])
			}
			if prev := inferred[item.slot-1]; len(prev) > 0 && typeKey(prev) != typeKey(canon) {
				return diag(t.Pos, "conflicting generic inference for %s; use explicit type arguments", d.params[item.slot-1])
			}
			inferred[item.slot-1] = canon
		}
		return nil
	}
	for j, r := range formal {
		f := d.body[r[0]:r[1]]
		if len(f) < 3 || f[1].Kind != ":" {
			continue
		}
		a := actual[j]
		if typ := inferExpressionType(ts[a[0]:a[1]], scope, 0); len(typ) > 0 {
			if e := merge(f[2:], typ, false); e != nil {
				return "", e
			}
		}
	}
	for _, typ := range inferred {
		if len(typ) == 0 {
			if expected, ret := inferenceExpected(ts, open, actual, scope), inferenceReturn(d.body); len(expected) > 0 && len(ret) > 0 {
				if e := merge(ret, expected, true); e != nil {
					return "", e
				}
			}
			break
		}
	}
	args := []Token{{"[", "[", t.Pos}}
	for j, p := range d.params {
		typ := inferred[j]
		if len(typ) == 0 {
			return "", diag(t.Pos, "cannot infer generic parameter %s; use explicit type arguments", p)
		}
		if j > 0 {
			args = append(args, Token{",", ",", t.Pos})
		}
		args = append(args, typ...)
	}
	args = append(args, Token{"]", "]", t.Pos})
	i := 0
	return c.instantiate(t, args, &i, pending)
}

// End of one complete type, excluding a following comma or closing bracket.
// Bound recursive nesting to avoid stack exhaustion from adversarial input.
func inferenceTypeEnd(ts []Token, i, depth int) int {
	if depth > 64 || i >= len(ts) {
		return -1
	}
	for i+1 < len(ts) && ts[i].Kind == "[" && ts[i+1].Kind == "]" {
		i += 2
	}
	if i >= len(ts) || ts[i].Kind != "IDENT" {
		return -1
	}
	isMap := ts[i].Text == "map"
	i++
	if i < len(ts) && ts[i].Kind == "[" {
		i = inferenceTypeEnd(ts, i+1, depth+1)
		if i < 0 {
			return -1
		}
		for i < len(ts) && ts[i].Kind == "," && !isMap {
			i = inferenceTypeEnd(ts, i+1, depth+1)
			if i < 0 {
				return -1
			}
		}
		if i >= len(ts) || ts[i].Kind != "]" {
			return -1
		}
		i++
		if isMap {
			i = inferenceTypeEnd(ts, i, depth+1)
			if i < 0 {
				return -1
			}
		}
	} else if isMap {
		return -1
	}
	if i < len(ts) && ts[i].Kind == "?" {
		i++
	}
	return i
}

type inferenceEvidence struct {
	slot int
	typ  []Token
}

func inferenceCanonicalToken(t Token) string {
	if t.Kind == "IDENT" {
		if t.Text == "int64" {
			return "int"
		}
		if t.Text == "float" {
			return "float64"
		}
	}
	return t.Text
}

// Inference operates on parsed type trees rather than matching token shapes.
// Ranges are retained only for rendering the chosen legacy ABI specialization.
// Parameter names resolve to their declaration's slots before unification.
type genericTypePattern struct {
	name       string
	slot       int
	start, end int
	children   []*genericTypePattern
}

func parseGenericTypePattern(ts []Token, at *int, slots map[string]int, depth int) *genericTypePattern {
	if depth > 64 || *at >= len(ts) {
		return nil
	}
	start := *at
	take := func(kind string) bool {
		if *at < len(ts) && ts[*at].Kind == kind {
			*at++
			return true
		}
		return false
	}
	n := &genericTypePattern{start: start}
	if take("[") {
		if !take("]") {
			return nil
		}
		n.name = "[]"
		child := parseGenericTypePattern(ts, at, slots, depth+1)
		if child == nil {
			return nil
		}
		n.children = append(n.children, child)
	} else {
		if ts[*at].Kind != "IDENT" {
			return nil
		}
		t := ts[*at]
		*at++
		n.name = inferenceCanonicalToken(t)
		n.slot = slots[t.Text]
		if n.slot > 0 {
			n.name = t.Text
		}
		if n.name == "map" {
			if !take("[") {
				return nil
			}
			k := parseGenericTypePattern(ts, at, slots, depth+1)
			if k == nil || !take("]") {
				return nil
			}
			v := parseGenericTypePattern(ts, at, slots, depth+1)
			if v == nil {
				return nil
			}
			n.children = append(n.children, k, v)
		} else {
			if take("[") {
				if n.slot != 0 {
					return nil
				}
				for {
					child := parseGenericTypePattern(ts, at, slots, depth+1)
					if child == nil {
						return nil
					}
					n.children = append(n.children, child)
					if !take(",") {
						break
					}
				}
				if !take("]") {
					return nil
				}
			}
			n.end = *at
			// Nullable spelling is structurally the same as Option[T].
			for take("?") {
				n = &genericTypePattern{name: "Option", start: start, end: *at, children: []*genericTypePattern{n}}
			}
		}
	}
	n.end = *at
	return n
}
func inferenceMatch(formal, actual []Token, slots map[string]int) ([]inferenceEvidence, bool) {
	i, j := 0, 0
	f := parseGenericTypePattern(formal, &i, slots, 0)
	a := parseGenericTypePattern(actual, &j, nil, 0)
	if f == nil || a == nil || i != len(formal) || j != len(actual) {
		return nil, false
	}
	var out []inferenceEvidence
	var match func(*genericTypePattern, *genericTypePattern) bool
	match = func(f, a *genericTypePattern) bool {
		if f.slot > 0 {
			out = append(out, inferenceEvidence{f.slot, actual[a.start:a.end]})
			return true
		}
		if f.name != a.name || len(f.children) != len(a.children) {
			return false
		}
		for i := range f.children {
			if !match(f.children[i], a.children[i]) {
				return false
			}
		}
		return true
	}
	ok := match(f, a)
	return out, ok
}
