package tj

import (
	"fmt"
	"strings"
)

const callableMaxArity = 8

// Count top-level arguments in a type list without interpreting nested types.
func callableTypeList(ts []Token, open int) (int, int) {
	n, depth := 1, 0
	for i := open + 1; i < len(ts); i++ {
		switch ts[i].Kind {
		case "[":
			depth++
		case "]":
			if depth == 0 {
				if i == open+1 {
					return 0, i
				}
				return n, i
			}
			depth--
		case ",":
			if depth == 0 {
				n++
			}
		case "NEWLINE", "EOF":
			return 0, -1
		}
	}
	return 0, -1
}

func callableContractName(n int, noResult bool) string {
	if n == 1 && !noResult {
		return "Callable"
	}
	suffix := "value"
	if noResult {
		suffix = "void"
	}
	return fmt.Sprintf("__tj_local_callable_type_%d_%s", n, suffix)
}

func (c *templateContext) builtinCallable(n int, noResult bool) string {
	name := callableContractName(n, noResult)
	if _, ok := c.defs[name]; ok {
		return name
	}
	params := []string{}
	source := "interface Callable:\n    fn call(self"
	for j := 0; j < n; j++ {
		p := fmt.Sprintf("A%d", j)
		params = append(params, p)
		source += fmt.Sprintf(", value%d: %s", j, p)
	}
	params = append(params, "R") // void contracts carry a dummy int type argument
	source += ")"
	if !noResult {
		source += " -> R"
	}
	source += "\n"
	toks, e := Lex(source)
	if e != nil {
		panic(e)
	}
	toks[1].Text = name
	c.defs[name] = bindTemplate(params, toks[:len(toks)-1], nil)
	return name
}

// Rewrite public Callable type names to arity-specific nominal interfaces.
// Run before template collection, including nested types and template bodies.
func (c *templateContext) callableTypes(ts []Token) ([]Token, error) {
	var out []Token
	for i, t := range ts {
		if t.Kind != "IDENT" || t.Text != "Callable" || i+1 >= len(ts) || ts[i+1].Kind != "[" {
			continue
		}
		if i > 0 && (ts[i-1].Kind == "interface" || ts[i-1].Kind == "struct" || ts[i-1].Kind == "class" || ts[i-1].Kind == "fn" || ts[i-1].Kind == "enum") {
			continue
		}
		count, end := callableTypeList(ts, i+1)
		if count < 1 || count > callableMaxArity+1 {
			return nil, diag(t.Pos, "Callable requires 0 to 8 argument types and a return type")
		}
		noResult := ts[end-1].Kind == "IDENT" && ts[end-1].Text == "void" && (ts[end-2].Kind == "," || ts[end-2].Kind == "[")
		if out == nil {
			out = append([]Token(nil), ts...)
		}
		out[i].Text = c.builtinCallable(count-1, noResult)
		if noResult {
			out[end-1].Text = "int"
		}
	}
	if out == nil {
		return ts, nil
	}
	return out, nil
}

// Named functions and explicit bound environments become ordinary traced classes.
func (c *templateContext) callable(t Token, ts []Token, i *int, pending *[][]Token) ([]Token, error) {
	bound := t.Text == "bind"
	offset := 0
	if bound {
		offset = 1
	}
	count, end := callableTypeList(ts, *i)
	n := count - offset - 1
	if n < 0 || n > callableMaxArity {
		return nil, diag(t.Pos, "callable requires 0 to 8 argument types and a return type")
	}
	noResult := ts[end-1].Kind == "IDENT" && ts[end-1].Text == "void" && (ts[end-2].Kind == "," || ts[end-2].Kind == "[")
	contractName := c.builtinCallable(n, noResult)
	*i++
	types := make([][]Token, count)
	var key strings.Builder
	for j := 0; j < count; j++ {
		if j > 0 {
			if *i >= len(ts) || ts[*i].Kind != "," {
				return nil, diag(t.Pos, "wrong callable type argument count")
			}
			*i++
		}
		if noResult && j == count-1 {
			types[j] = []Token{{"IDENT", "int", t.Pos}}
			*i++
		} else {
			a, e := c.arg(ts, i, pending)
			if e != nil {
				return nil, e
			}
			types[j] = a
		}
		var s strings.Builder
		for _, tok := range types[j] {
			s.WriteString(tok.Text)
		}
		fmt.Fprintf(&key, "_%x", s.String())
	}
	if *i+2 >= len(ts) || ts[*i].Kind != "]" || ts[*i+1].Kind != "(" || ts[*i+2].Kind != "IDENT" {
		return nil, diag(t.Pos, "expected named function in callable constructor")
	}
	target := ts[*i+2]
	*i += 3
	if *i >= len(ts) || (!bound && ts[*i].Kind != ")") || (bound && ts[*i].Kind != ",") {
		return nil, diag(t.Pos, "expected callable capture or closing parenthesis")
	}
	if bound {
		*i++
	}
	name := fmt.Sprintf("__tj_local_callable_%s_%d_%s%s_%s", t.Text, len(target.Text), target.Text, key.String(), contractName)
	if !c.instances[name] {
		if len(c.instances) >= 256 {
			return nil, diag(t.Pos, "generic specialization limit (256) exceeded")
		}
		c.instances[name] = true
		source := "class Wrapper implements Contract:\n    fn init(self):\n        return\n"
		if bound {
			source = "class Wrapper implements Contract:\n    private captured: Capture\n    fn init(self, captured: Capture):\n        self.captured = captured\n"
		}
		source += "    fn call(self"
		args := []string{}
		if bound {
			args = append(args, "self.captured")
		}
		for j := 0; j < n; j++ {
			source += fmt.Sprintf(", arg%d: Argument%d", j, j)
			args = append(args, fmt.Sprintf("arg%d", j))
		}
		source += ")"
		if noResult {
			source += ":\n        Target(" + strings.Join(args, ", ") + ")\n"
		} else {
			source += " -> Return:\n        return Target(" + strings.Join(args, ", ") + ")\n"
		}
		toks, e := Lex(source)
		if e != nil {
			return nil, e
		}
		contract := []Token{{"IDENT", contractName, t.Pos}, {"[", "[", t.Pos}}
		for j := offset; j < count; j++ {
			if j > offset {
				contract = append(contract, Token{",", ",", t.Pos})
			}
			contract = append(contract, types[j]...)
		}
		contract = append(contract, Token{"]", "]", t.Pos})
		replacements := map[string][]Token{"Wrapper": {{"IDENT", name, t.Pos}}, "Contract": contract, "Capture": types[0], "Return": types[count-1], "Target": {target}}
		for j := 0; j < n; j++ {
			replacements[fmt.Sprintf("Argument%d", j)] = types[offset+j]
		}
		var body []Token
		for _, v := range toks[:len(toks)-1] {
			if a, ok := replacements[v.Text]; ok {
				body = append(body, a...)
			} else {
				body = append(body, v)
			}
		}
		*pending = append(*pending, body)
	}
	return []Token{{"IDENT", name, t.Pos}, {"(", "(", t.Pos}}, nil
}
