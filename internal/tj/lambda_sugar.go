package tj

import "fmt"

// Expression-bodied lambda sugar. Captures are snapshots of the binding value,
// not mutable shared cells. The generated environment is an ordinary GC-traced
// struct. Restrict v1 to direct non-generic free-function bodies and bindings
// with known source types (parameters, annotated locals, scalar literals).
func lambdaToken(t Token, k, text string) Token { return Token{k, text, t.Pos} }
func lambdaIdent(t Token, text string) Token    { return lambdaToken(t, "IDENT", text) }
func lambdaSplitTypes(ts []Token, open, end int) [][]Token {
	var types [][]Token
	depth, start := 0, open+1
	for j := start; j < end; j++ {
		switch ts[j].Kind {
		case "[":
			depth++
		case "]":
			depth--
		case ",":
			if depth == 0 {
				types = append(types, ts[start:j])
				start = j + 1
			}
		}
	}
	return append(types, ts[start:end])
}
func lambdaBinding(line []Token, env map[string][]Token) {
	if len(line) < 3 {
		return
	}
	if line[0].Kind == "let" || line[0].Kind == "var" {
		if line[1].Kind != "IDENT" {
			return
		}
		if line[2].Kind == "," {
			for j := 1; j < len(line) && line[j].Kind == "IDENT"; j += 2 {
				env[line[j].Text] = nil
				if j+1 >= len(line) || line[j+1].Kind != "," {
					break
				}
			}
			return
		}
		name := line[1].Text
		env[name] = nil
		if line[2].Kind == ":" {
			for j := 3; j < len(line); j++ {
				if line[j].Kind == "=" {
					env[name] = line[3:j]
					return
				}
			}
		}
		if line[2].Kind == "=" {
			if typ := literalInference(line[3:]); typ != "" {
				env[name] = []Token{lambdaIdent(line[1], typ)}
			}
		}
	} else if line[0].Kind == "IDENT" && line[1].Kind == ":=" {
		env[line[0].Text] = nil
		if typ := literalInference(line[2:]); typ != "" {
			env[line[0].Text] = []Token{lambdaIdent(line[0], typ)}
		}
	}
	if line[0].Kind == "fn" && line[1].Kind == "IDENT" {
		env[line[1].Text] = nil
	}
}
func lambdaFunctionEnv(line []Token) (string, map[string][]Token) {
	env := map[string][]Token{}
	if len(line) < 4 || line[0].Kind != "fn" || line[1].Kind != "IDENT" || line[2].Kind != "(" {
		return "", env
	}
	args, ok := argumentRanges(line, 2)
	if !ok {
		return "", env
	}
	for _, r := range args {
		a := line[r[0]:r[1]]
		if len(a) < 3 || a[0].Kind != "IDENT" || a[1].Kind != ":" {
			return "", env
		}
		end := len(a)
		for j := 2; j < end; j++ {
			if a[j].Kind == "=" {
				end = j
				break
			}
		}
		env[a[0].Text] = a[2:end]
	}
	return line[1].Text, env
}
func lambdaAt(line []Token, start int, owner string, env map[string][]Token) ([]Token, []Token, int, error) {
	return lambdaAtDepth(line, start, owner, env, 0, nil)
}
func lambdaAtDepth(line []Token, start int, owner string, env map[string][]Token, level int, statements []Token) ([]Token, []Token, int, error) {
	t := line[start]
	bad := func(msg string) ([]Token, []Token, int, error) { return nil, nil, 0, diag(t.Pos, "%s", msg) }
	if level >= 16 {
		return bad("lambda nesting limit exceeded")
	}
	if owner == "" {
		return bad("lambda requires a direct non-generic free-function body")
	}
	count, end := callableTypeList(line, start+1)
	n := count - 1
	if n < 0 || n > 8 || end+1 >= len(line) || line[end+1].Kind != "(" {
		return bad("lambda requires argument types, return type and a parenthesized expression body")
	}
	types := lambdaSplitTypes(line, start+1, end)
	for _, a := range types {
		if len(a) == 0 {
			return bad("empty lambda type")
		}
	}
	j := end + 2
	params := []Token{}
	local := map[string]bool{}
	for k := 0; k < n; k++ {
		if k > 0 {
			if j >= len(line) || line[j].Kind != "," {
				return bad("wrong lambda parameter count")
			}
			j++
		}
		if j >= len(line) || line[j].Kind != "IDENT" || local[line[j].Text] {
			return bad("invalid or duplicate lambda parameter")
		}
		params = append(params, line[j])
		local[line[j].Text] = true
		j++
	}
	var raw []Token
	next := 0
	blockBody := statements != nil
	if blockBody {
		if j+2 != len(line) || line[j].Kind != ")" || line[j+1].Kind != ":" {
			return bad("statement lambda must end with ): and an indented body")
		}
		raw = statements
		next = len(line)
	} else {
		if j >= len(line) || line[j].Kind != ":" {
			return bad("expected : after lambda parameter names")
		}
		j++
		bodyStart := j
		depth := 0
		for ; j < len(line); j++ {
			k := line[j].Kind
			if k == ")" && depth == 0 {
				break
			}
			if k == "(" || k == "[" || k == "{" {
				depth++
			}
			if k == ")" || k == "]" || k == "}" {
				depth--
				if depth < 0 {
					return bad("invalid lambda body")
				}
			}
		}
		if j >= len(line) || j == bodyStart {
			return bad("unterminated or empty lambda body")
		}
		raw = line[bodyStart:j]
		next = j + 1
	}
	name := fmt.Sprintf("__tj_local_lambda_%d_%s_%d_%d", len(owner), owner, t.Pos.Line, t.Pos.Col)
	// Lower children before scanning outer captures. A child's constructor
	// mentions only its free values, so shadowed child parameters never leak.
	childEnv := make(map[string][]Token, len(env)+len(params))
	for k, v := range env {
		childEnv[k] = v
	}
	for k, v := range params {
		childEnv[v.Text] = types[k]
	}
	var expr, nested []Token
	if blockBody {
		var err error
		expr, nested, err = lowerLambdaBlock(raw, name, childEnv, level)
		if err != nil {
			return nil, nil, 0, err
		}
		if err = validateLambdaStatements(expr, env, local); err != nil {
			return nil, nil, 0, err
		}
	} else {
		for k := 0; k < len(raw); {
			if raw[k].Kind == "IDENT" && raw[k].Text == "lambda" && k+1 < len(raw) && raw[k+1].Kind == "[" {
				a, b, end, e := lambdaAtDepth(raw, k, name, childEnv, level+1, nil)
				if e != nil {
					return nil, nil, 0, e
				}
				expr = append(expr, a...)
				nested = append(nested, b...)
				k = end
			} else {
				expr = append(expr, raw[k])
				k++
			}
		}
	}
	captureName := name + "_env"
	envName := name + "_value"
	capNames := []string{}
	capIndex := map[string]int{}
	body := []Token{}
	for k, v := range expr {
		if v.Kind == "FSTRING" || v.Kind == "self" || v.Kind == "?" {
			return bad("lambda body does not support interpolation, self or propagation")
		}
		if v.Kind == "IDENT" && !local[v.Text] && (k == 0 || expr[k-1].Kind != ".") && !(k+1 < len(expr) && expr[k+1].Kind == ":" && k > 0 && (expr[k-1].Kind == "{" || expr[k-1].Kind == ",")) {
			if typ, exists := env[v.Text]; exists {
				if len(typ) == 0 {
					return bad("lambda capture " + v.Text + " requires a declared type or scalar literal initializer")
				}
				index, seen := capIndex[v.Text]
				if !seen {
					index = len(capNames)
					capIndex[v.Text] = index
					capNames = append(capNames, v.Text)
				}
				body = append(body, lambdaIdent(t, envName), lambdaToken(t, ".", "."), lambdaIdent(t, fmt.Sprintf("field%d", index)))
				continue
			}
		}
		body = append(body, v)
	}
	// Build the environment and helper using the exact source type tokens.
	makeToken := func(k string) Token { return lambdaToken(t, k, k) }
	id := func(s string) Token { return lambdaIdent(t, s) }
	generated := nested
	if len(capNames) > 0 {
		generated = append(generated, makeToken("struct"), id(captureName), makeToken(":"), makeToken("NEWLINE"), makeToken("INDENT"))
		for k, c := range capNames {
			generated = append(generated, id(fmt.Sprintf("field%d", k)), makeToken(":"))
			generated = append(generated, env[c]...)
			generated = append(generated, makeToken("NEWLINE"))
		}
		generated = append(generated, makeToken("DEDENT"))
	}
	generated = append(generated, makeToken("fn"), id(name), makeToken("("))
	if len(capNames) > 0 {
		generated = append(generated, id(envName), makeToken(":"), id(captureName))
	}
	for k, p := range params {
		if k > 0 || len(capNames) > 0 {
			generated = append(generated, makeToken(","))
		}
		generated = append(generated, p, makeToken(":"))
		generated = append(generated, types[k]...)
	}
	generated = append(generated, makeToken(")"))
	ret := types[n]
	noResult := len(ret) == 1 && ret[0].Text == "void"
	if !noResult {
		generated = append(generated, makeToken("->"))
		generated = append(generated, ret...)
	}
	generated = append(generated, makeToken(":"), makeToken("NEWLINE"), makeToken("INDENT"))
	if !noResult && !blockBody {
		generated = append(generated, makeToken("return"))
	}
	generated = append(generated, body...)
	if !blockBody {
		generated = append(generated, makeToken("NEWLINE"))
	}
	generated = append(generated, makeToken("DEDENT"))
	construct := "fnref"
	if len(capNames) > 0 {
		construct = "bind"
	}
	replacement := []Token{id(construct), makeToken("[")}
	if len(capNames) > 0 {
		replacement = append(replacement, id(captureName), makeToken(","))
	}
	for k, a := range types {
		if k > 0 {
			replacement = append(replacement, makeToken(","))
		}
		replacement = append(replacement, a...)
	}
	replacement = append(replacement, makeToken("]"), makeToken("("), id(name))
	if len(capNames) > 0 {
		replacement = append(replacement, makeToken(","), id(captureName), makeToken("{"))
		for k, c := range capNames {
			if k > 0 {
				replacement = append(replacement, makeToken(","))
			}
			replacement = append(replacement, id(fmt.Sprintf("field%d", k)), makeToken(":"), id(c))
		}
		replacement = append(replacement, makeToken("}"))
	}
	replacement = append(replacement, makeToken(")"))
	return replacement, generated, next, nil
}

// A nested statement closure is lowered with the lexical types at its
// declaration, not the set of names from the entire outer block. Its generated
// constructor participates in the parent's free-variable scan.
func lowerLambdaBlock(raw []Token, owner string, env map[string][]Token, level int) ([]Token, []Token, error) {
	var out, helpers []Token
	var scopes []map[string][]Token
	var lastLine []Token
	for i := 0; i < len(raw); {
		t := raw[i]
		if t.Kind == "INDENT" {
			scopes = append(scopes, env)
			env = lambdaChildEnv(env, lastLine, false)
			out = append(out, t)
			i++
			continue
		}
		if t.Kind == "DEDENT" {
			if len(scopes) == 0 {
				return nil, nil, diag(t.Pos, "unbalanced lambda block")
			}
			env = scopes[len(scopes)-1]
			scopes = scopes[:len(scopes)-1]
			out = append(out, t)
			i++
			continue
		}
		start := i
		for i < len(raw) && raw[i].Kind != "NEWLINE" {
			i++
		}
		line := raw[start:i]
		blockEnd := -1
		for j := 0; j < len(line); {
			v := line[j]
			if v.Kind != "IDENT" || v.Text != "lambda" || j+1 >= len(line) || line[j+1].Kind != "[" {
				out = append(out, v)
				j++
				continue
			}
			var block []Token
			if lambdaBlockHeader(line) {
				blockEnd = lambdaBlockEnd(raw, i)
				if blockEnd < 0 {
					return nil, nil, diag(v.Pos, "nested statement lambda requires an indented body")
				}
				if !(j == 1 && line[0].Kind == "return") && !(j >= 3 && (line[0].Kind == "let" || line[0].Kind == "var") && line[j-1].Kind == "=") && !(j == 2 && line[1].Kind == ":=") {
					return nil, nil, diag(v.Pos, "statement lambda must be a complete binding initializer or return value")
				}
				block = raw[i+2 : blockEnd]
			}
			replacement, generated, next, err := lambdaAtDepth(line, j, owner, env, level+1, block)
			if err != nil {
				return nil, nil, err
			}
			out = append(out, replacement...)
			helpers = append(helpers, generated...)
			j = next
		}
		if len(line) > 0 {
			lambdaBinding(line, env)
		}
		lastLine = line
		if i < len(raw) {
			out = append(out, raw[i])
			i++
		}
		if blockEnd >= 0 {
			i = blockEnd + 1
		}
	}
	return out, helpers, nil
}

// Inherit lexical types, but mask new loop/catch/match bindings. Local named
// functions have their own scope and are deliberately excluded from lowering.
func lambdaChildEnv(parent map[string][]Token, header []Token, matchArm bool) map[string][]Token {
	env := make(map[string][]Token, len(parent))
	for k, v := range parent {
		env[k] = v
	}
	for k := range lambdaScopeSeed(header, matchArm) {
		env[k] = nil
	}
	return env
}
func lambdaTokens(ts []Token) ([]Token, error) {
	found := false
	for i := 0; i+1 < len(ts); i++ {
		if ts[i].Kind == "IDENT" && ts[i].Text == "lambda" && ts[i+1].Kind == "[" {
			found = true
			break
		}
	}
	if !found {
		return ts, nil
	}
	var out, helpers []Token
	depth := 0
	owner := ""
	env := map[string][]Token{}
	hasLambda, hasLocal := false, false
	var stack []map[string][]Token
	var matchStack []bool
	var lastLine []Token
	var lastMatchArm bool
	for i := 0; i < len(ts); {
		t := ts[i]
		if t.Kind == "EOF" {
			out = append(out, helpers...)
			out = append(out, t)
			return out, nil
		}
		if t.Kind == "INDENT" || t.Kind == "DEDENT" {
			if t.Kind == "INDENT" {
				stack = append(stack, env)
				matchStack = append(matchStack, len(lastLine) > 0 && lastLine[0].Kind == "match")
				if depth > 0 {
					env = lambdaChildEnv(env, lastLine, lastMatchArm)
				}
				depth++
			} else {
				depth--
				env = stack[len(stack)-1]
				stack = stack[:len(stack)-1]
				matchStack = matchStack[:len(matchStack)-1]
			}
			out = append(out, t)
			i++
			continue
		}
		start := i
		for i < len(ts) && ts[i].Kind != "NEWLINE" && ts[i].Kind != "EOF" {
			i++
		}
		line := ts[start:i]
		if depth == 0 {
			owner, env = lambdaFunctionEnv(line)
			hasLambda, hasLocal = false, false
		}
		if depth > 0 && owner != "" && len(line) > 0 && line[0].Kind == "fn" {
			hasLocal = true
			if hasLambda {
				return nil, diag(line[0].Pos, "lambda and local function declarations cannot share a function in this preview")
			}
		}
		blockEnd := -1
		for j := 0; j < len(line); {
			v := line[j]
			if v.Kind == "IDENT" && v.Text == "lambda" && j+1 < len(line) && line[j+1].Kind == "[" {
				if depth < 1 || owner == "" {
					return nil, diag(v.Pos, "lambda requires a direct non-generic free-function body")
				}
				hasLambda = true
				if hasLocal {
					return nil, diag(v.Pos, "lambda and local function declarations cannot share a function in this preview")
				}
				var a, b []Token
				var next int
				var e error
				if lambdaBlockHeader(line) {
					blockEnd = lambdaBlockEnd(ts, i)
					if blockEnd < 0 {
						return nil, diag(v.Pos, "statement lambda requires an indented body")
					}
					if !(j == 1 && line[0].Kind == "return") && !(j >= 3 && (line[0].Kind == "let" || line[0].Kind == "var") && line[j-1].Kind == "=") && !(j == 2 && line[1].Kind == ":=") {
						return nil, diag(v.Pos, "statement lambda must be a complete binding initializer or return value")
					}
					a, b, next, e = lambdaAtDepth(line, j, owner, env, 0, ts[i+2:blockEnd])
				} else {
					a, b, next, e = lambdaAt(line, j, owner, env)
				}
				if e != nil {
					return nil, e
				}
				out = append(out, a...)
				helpers = append(helpers, b...)
				j = next
			} else {
				out = append(out, v)
				j++
			}
		}
		if depth > 0 && owner != "" {
			lambdaBinding(line, env)
		}
		lastLine = line
		lastMatchArm = depth > 0 && matchStack[len(matchStack)-1]
		if blockEnd >= 0 {
			out = append(out, ts[i])
			i = blockEnd + 1
			continue
		}
		if i < len(ts) && ts[i].Kind == "NEWLINE" {
			out = append(out, ts[i])
			i++
		}
	}
	return out, nil
}

// Statement lambdas initially require distinct local binding names from the
// captured environment; parameters may shadow as usual. This prevents token
// lowering from mistaking a local declaration or loop binding for a capture.
func validateLambdaStatements(ts []Token, env map[string][]Token, params map[string]bool) error {
	for i := 0; i < len(ts); {
		if ts[i].Kind == "INDENT" || ts[i].Kind == "DEDENT" {
			i++
			continue
		}
		start := i
		for i < len(ts) && ts[i].Kind != "NEWLINE" {
			i++
		}
		line := ts[start:i]
		i++
		if len(line) == 0 {
			continue
		}
		for _, v := range line {
			if v.Kind == "fn" || v.Kind == "match" || (v.Kind == "IDENT" && v.Text == "lambda") {
				return diag(v.Pos, "statement lambda does not yet support local functions, match or nested lambda declarations")
			}
		}
		for _, b := range lambdaScopeBindings(line) {
			if _, ok := env[b.Text]; ok && !params[b.Text] {
				return diag(b.Pos, "statement lambda local shadows captured binding %s", b.Text)
			}
		}
		for b := range lambdaScopeSeed(line, false) {
			if _, ok := env[b]; ok && !params[b] {
				return diag(line[0].Pos, "statement lambda local shadows captured binding %s", b)
			}
		}
		for j, v := range line {
			if v.Kind != "IDENT" || params[v.Text] || j+1 >= len(line) || (j > 0 && line[j-1].Kind == ".") {
				continue
			}
			if _, ok := env[v.Text]; !ok {
				continue
			}
			switch line[j+1].Kind {
			case "=", "+=", "-=", "*=", "/=", "%=", "++", "--", ":=", "&=", "|=", "^=", "<<=", ">>=":
				return diag(v.Pos, "cannot rebind a snapshot capture; mutate an explicit CaptureCell instead (captures hold values from closure construction)")
			}
		}
	}
	return nil
}
func lambdaBlockEnd(ts []Token, newline int) int {
	if newline+1 >= len(ts) || ts[newline+1].Kind != "INDENT" {
		return -1
	}
	depth := 1
	for i := newline + 2; i < len(ts); i++ {
		switch ts[i].Kind {
		case "INDENT":
			depth++
		case "DEDENT":
			depth--
			if depth == 0 {
				return i
			}
		}
	}
	return -1
}
func lambdaBlockHeader(line []Token) bool {
	if len(line) < 3 || line[len(line)-2].Kind != ")" || line[len(line)-1].Kind != ":" {
		return false
	}
	for i := 0; i+1 < len(line); i++ {
		if line[i].Kind == "IDENT" && line[i].Text == "lambda" && line[i+1].Kind == "[" {
			_, end := callableTypeList(line, i+1)
			if end <= i || end+1 >= len(line)-1 || line[end+1].Kind != "(" {
				continue
			}
			ok := true
			for j := end + 2; j < len(line)-2; j++ {
				want := "IDENT"
				if (j-end-2)%2 == 1 {
					want = ","
				}
				if line[j].Kind != want {
					ok = false
					break
				}
			}
			if ok {
				return true
			}
		}
	}
	return false
}
