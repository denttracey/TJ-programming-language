package tj

// Lexical bindings used by the remaining lambda token scanner.
func lambdaScopeBindings(line []Token) []Token {
	var names []Token
	if len(line) < 3 {
		return names
	}
	if line[0].Kind == "let" || line[0].Kind == "var" {
		for i := 1; i < len(line) && line[i].Kind == "IDENT"; i += 2 {
			names = append(names, line[i])
			if i+1 >= len(line) || line[i+1].Kind != "," {
				break
			}
		}
	} else if line[0].Kind == "IDENT" && line[1].Kind == ":=" {
		names = append(names, line[0])
	}
	return names
}
func lambdaScopeSeed(line []Token, arm bool) map[string]bool {
	seen := map[string]bool{}
	if len(line) == 0 {
		return seen
	}
	if line[0].Kind == "catch" && len(line) > 1 && line[1].Kind == "IDENT" {
		seen[line[1].Text] = true
		return seen
	}
	if line[0].Kind == "for" && len(line) > 2 {
		if line[1].Kind == "IDENT" && (line[2].Kind == ":=" || line[2].Text == "in") {
			seen[line[1].Text] = true
		}
		if (line[1].Kind == "let" || line[1].Kind == "var") && line[2].Kind == "IDENT" {
			seen[line[2].Text] = true
		}
		return seen
	}
	fn := false
	for _, t := range line {
		if t.Kind == "fn" {
			fn = true
			break
		}
	}
	if !fn && !arm {
		return seen
	}
	for i, t := range line {
		if t.Kind == "(" {
			if args, ok := argumentRanges(line, i); ok {
				for _, r := range args {
					if line[r[0]].Kind == "IDENT" || line[r[0]].Kind == "self" {
						seen[line[r[0]].Text] = true
					}
				}
			}
			break
		}
	}
	return seen
}
