package tj

import (
	"strconv"
	"strings"
	"tjlang/internal/tj/ir"
)

// This closed-world pass analyzes only direct, compiler-generated function
// definitions and call sites. A summary is a proof for one managed parameter,
// not a claim about all of the parameters or about arbitrary heap objects.
// Unknown uses fail closed; recursive candidates are validated to convergence. Only reference-free
// scalar boxes are eligible for promotion; stack object tracing is not needed.
const escapeMaxParams = 8
const escapeMaxLines = 768
const escapeMaxAliases = 16

type escapeSignature struct {
	name, result string
	args         []string
}

func escapeHeader(line string) escapeSignature {
	if !strings.HasPrefix(line, "define ") || !strings.HasSuffix(line, ") {") {
		return escapeSignature{}
	}
	at := strings.Index(line, " @tj_fn_")
	if at < 0 {
		return escapeSignature{}
	}
	result := line[len("define "):at]
	if result != "i64" && result != "double" && result != "i1" && result != "ptr" {
		return escapeSignature{}
	}
	rest := line[at+2:]
	open := strings.IndexByte(rest, '(')
	if open < 0 {
		return escapeSignature{}
	}
	args := strings.Split(rest[open+1:len(rest)-3], ", ")
	if len(args) > escapeMaxParams {
		return escapeSignature{}
	}
	for i, arg := range args {
		suffix := " %arg" + strconv.Itoa(i)
		if arg != "ptr"+suffix && arg != "i64"+suffix && arg != "double"+suffix && arg != "i1"+suffix {
			return escapeSignature{}
		}
	}
	return escapeSignature{name: rest[:open], result: result, args: args}
}

func escapeDirectCall(line string) escapeSignature {
	s := strings.TrimSpace(line)
	at := strings.Index(s, " = call ")
	if at < 0 || !strings.HasSuffix(s, ")") {
		return escapeSignature{}
	}
	rhs := s[at+len(" = call "):]
	sep := strings.Index(rhs, " @")
	if sep < 0 {
		return escapeSignature{}
	}
	result := rhs[:sep]
	if result != "i64" && result != "double" && result != "i1" && result != "ptr" {
		return escapeSignature{}
	}
	rest := rhs[sep+2:]
	open := strings.IndexByte(rest, '(')
	if open < 0 {
		return escapeSignature{}
	}
	return escapeSignature{name: rest[:open], result: result, args: strings.Split(rest[open+1:len(rest)-1], ", ")}
}

func escapeKey(name string, i int) string { return name + "#" + strconv.Itoa(i) }
func escapeUses(line, name string) int {
	count := 0
	for {
		i := strings.Index(line, name)
		if i < 0 {
			return count
		}
		line = line[i+len(name):]
		if len(line) == 0 || !irNameByte(line[0]) {
			count++
		}
	}
}
func escapeRoot(lines []string, i int, name string) bool {
	if i == 0 {
		return false
	}
	prev := strings.TrimSpace(lines[i-1])
	at := strings.Index(prev, " = getelementptr ptr, ptr %tj.gc.roots, i64 ")
	return at > 0 && strings.HasPrefix(prev, "%tj.gc.r") && strings.TrimSpace(lines[i]) == "store ptr "+name+", ptr "+prev[:at]
}

// Runtime whitelist: only helpers that neither retain the argument nor
// return it by alias. Scalar index reads return unboxed payloads. Pointer-returning reads and
// field helpers (whose parallel wrappers require a heap header) are excluded.
func escapeRuntimeArg(c escapeSignature, i int) bool {
	switch c.name {
	case "tj_unbox_int":
		return c.result == "i64" && len(c.args) == 1 && i == 0
	case "tj_unbox_float":
		return c.result == "double" && len(c.args) == 1 && i == 0
	case "tj_unbox_bool", "tj_truth":
		return c.result == "i1" && len(c.args) == 1 && i == 0
	case "tj_to_int", "tj_parse_int_checked", "tj_len":
		return c.result == "ptr" && len(c.args) == 1 && i == 0
	case "tj_binary", "tj_binary_opcode":
		return c.result == "ptr" && len(c.args) == 3 && (i == 1 || i == 2)
	case "tj_unary":
		return c.result == "ptr" && len(c.args) == 2 && i == 1
	case "tj_index_int":
		return c.result == "i64" && len(c.args) == 2
	case "tj_index_float":
		return c.result == "double" && len(c.args) == 2
	case "tj_index_bool":
		return c.result == "i1" && len(c.args) == 2
	case "tj_object_is":
		return c.result == "i1" && len(c.args) == 2 && i == 0
	}
	return false
}
func escapeCall(line, name string, summaries map[string]bool) bool {
	c := escapeDirectCall(line)
	if c.name == "" {
		return false
	}
	for i, arg := range c.args {
		if arg == "ptr "+name && (summaries[escapeKey(c.name, i)] || escapeRuntimeArg(c, i)) {
			return true
		}
	}
	return false
}

// The self-hosted backend can emit a boxed index followed by an unbox
// instead of a typed index helper. The index result may alias either input,
// so accept it only when every use is a compiler root mirror or an audited
// scalar unbox/truth call. Never accept a returned or stored index result.
func escapeIndexReadProof(lines []string, pos int, name string) bool {
	c := escapeDirectCall(lines[pos])
	if c.name != "tj_index" || c.result != "ptr" || len(c.args) != 2 || (c.args[0] != "ptr "+name && c.args[1] != "ptr "+name) {
		return false
	}
	s := strings.TrimSpace(lines[pos])
	at := strings.Index(s, " = call ")
	if at < 3 || !strings.HasPrefix(s, "%v") {
		return false
	}
	result := s[:at]
	consumers := 0
	for i := 1; i < len(lines); i++ {
		n := escapeUses(lines[i], result)
		if n == 0 {
			continue
		}
		if n != 1 {
			return false
		}
		if i == pos || escapeRoot(lines, i, result) {
			continue
		}
		use := escapeDirectCall(lines[i])
		if len(use.args) != 1 || use.args[0] != "ptr "+result || (use.name != "tj_unbox_int" && use.name != "tj_unbox_float" && use.name != "tj_unbox_bool" && use.name != "tj_truth") || !escapeRuntimeArg(use, 0) {
			return false
		}
		consumers++
	}
	return consumers > 0
}

// Follow only private pointer slots with exactly one store and no address escape.
// This is an alias proof, not general memory SSA or aggregate tracing.
func escapeLocalAlias(lines []string, store, name string) []string {
	prefix := "store ptr " + name + ", ptr "
	if !strings.HasPrefix(store, prefix) {
		return nil
	}
	slot := strings.TrimPrefix(store, prefix)
	if !strings.HasPrefix(slot, "%v") || slot == name {
		return nil
	}
	allocs, stores := 0, 0
	var loads []string
	suffix := " = load ptr, ptr " + slot
	for _, raw := range lines[1:] {
		s := strings.TrimSpace(raw)
		if escapeUses(s, slot) == 0 {
			continue
		}
		switch {
		case s == slot+" = alloca ptr":
			allocs++
		case s == store:
			stores++
		case strings.HasPrefix(s, "%v") && strings.HasSuffix(s, suffix) && escapeUses(s, slot) == 1:
			loads = append(loads, strings.TrimSuffix(s, suffix))
		default:
			return nil
		}
	}
	if allocs != 1 || stores != 1 || len(loads) == 0 || len(loads) > escapeMaxAliases {
		return nil
	}
	return loads
}

func escapeProve(lines []string, param int, summaries map[string]bool) bool {
	if len(lines) > escapeMaxLines {
		return false
	}
	number := strconv.Itoa(param)
	slot := "%arg.slot" + number
	arg := "%arg" + number
	initialStore := "store ptr " + arg + ", ptr " + slot
	loadSuffix := " = load ptr, ptr " + slot
	var aliases []string
	stores, allocs := 0, 0
	for i := 1; i < len(lines); i++ {
		s := strings.TrimSpace(lines[i])
		if escapeUses(s, slot) > 0 {
			switch {
			case s == slot+" = alloca ptr":
				allocs++
			case s == initialStore:
				stores++
			case strings.HasSuffix(s, loadSuffix) && strings.HasPrefix(s, "%v") && escapeUses(s, slot) == 1:
				aliases = append(aliases, strings.TrimSuffix(s, loadSuffix))
				if len(aliases) > escapeMaxAliases {
					return false
				}
			default:
				return false
			}
		}
	}
	if allocs != 1 || stores != 1 {
		return false
	}
	aliases = append(aliases, arg)
	defs := map[string]string{}
	for a := 0; a < len(aliases); a++ {
		name := aliases[a]
		for i := 1; i < len(lines); i++ {
			s := strings.TrimSpace(lines[i])
			n := escapeUses(s, name)
			if n == 0 {
				continue
			}
			if n != 1 {
				return false
			}
			if name == arg && s == initialStore {
				continue
			}
			if name != arg && (s == name+loadSuffix || s == defs[name]) {
				continue
			}
			if escapeRoot(lines, i, name) || escapeCall(s, name, summaries) || escapeIndexReadProof(lines, i, name) {
				continue
			}
			if loads := escapeLocalAlias(lines, s, name); len(loads) > 0 {
				slot := strings.TrimPrefix(s, "store ptr "+name+", ptr ")
				for _, load := range loads {
					if _, exists := defs[load]; exists || len(aliases) >= escapeMaxAliases {
						return false
					}
					defs[load] = load + " = load ptr, ptr " + slot
					aliases = append(aliases, load)
				}
				continue
			}
			return false
		}
	}
	return true
}
func inferEscapeSummaries(lines []string, functions [][2]int, facts map[string][]ir.BorrowFact) map[string]bool {
	summaries := map[string]bool{}
	// Start with eligible candidates and monotonically revoke failed proofs.
	// No candidate is consumed until the entire dependency graph is stable.
	callers := map[string][]int{}
	queue := make([]int, 0, len(functions))
	pending := make([]bool, len(functions))
	for n, f := range functions {
		if f[1]-f[0] > escapeMaxLines || escapeHeader(lines[f[0]]).name == "" {
			continue
		}
		sig := escapeHeader(lines[f[0]])
		for i, arg := range sig.args {
			if strings.HasPrefix(arg, "ptr ") {
				summaries[escapeKey(sig.name, i)] = true
			}
		}
		queue = append(queue, n)
		pending[n] = true
		seen := map[string]bool{}
		if typed, ok := facts[sig.name]; ok {
			for _, fact := range typed {
				for _, dep := range fact.Dependencies {
					if !seen[dep.Target] {
						callers[dep.Target] = append(callers[dep.Target], n)
						seen[dep.Target] = true
					}
				}
			}
			continue
		}
		for _, line := range lines[f[0]+1 : f[1]] {
			c := escapeDirectCall(line)
			if c.name != "" && !seen[c.name] {
				callers[c.name] = append(callers[c.name], n)
				seen[c.name] = true
			}
		}
	}
	for head := 0; head < len(queue); head++ {
		n := queue[head]
		pending[n] = false
		f := functions[n]
		sig := escapeHeader(lines[f[0]])
		changed := false
		for i, arg := range sig.args {
			if !strings.HasPrefix(arg, "ptr ") {
				continue
			}
			key := escapeKey(sig.name, i)
			if !summaries[key] {
				continue
			}
			safe := false
			if typed, ok := facts[sig.name]; ok {
				safe = i < len(typed) && typed[i].Safe
				if safe {
					for _, dep := range typed[i].Dependencies {
						if !summaries[escapeKey(dep.Target, dep.Parameter)] {
							safe = false
							break
						}
					}
				}
			} else {
				safe = escapeProve(lines[f[0]:f[1]], i, summaries)
			}
			if !safe {
				delete(summaries, key)
				changed = true
			}
		}
		if changed {
			for _, caller := range callers[sig.name] {
				if !pending[caller] {
					queue = append(queue, caller)
					pending[caller] = true
				}
			}
		}
	}
	return summaries
}
func interproceduralEscapeIR(text string) string { return interproceduralEscapeIRWithFacts(text, nil) }

func interproceduralEscapeIRWithFacts(text string, facts map[string][]ir.BorrowFact) string {
	lines := strings.Split(text, "\n")
	var functions [][2]int
	for i := 0; i < len(lines); i++ {
		if !strings.HasPrefix(lines[i], "define ") {
			continue
		}
		j := i + 1
		for j < len(lines) && lines[j] != "}" {
			j++
		}
		if j == len(lines) {
			return text
		}
		functions = append(functions, [2]int{i, j})
		i = j
	}
	summaries := inferEscapeSummaries(lines, functions, facts)
	if len(summaries) == 0 {
		return text
	}
	for _, f := range functions {
		if _, ok := facts[escapeHeader(lines[f[0]]).name]; ok {
			continue
		}
		if f[0]+1 >= f[1] || lines[f[0]+1] != "entry:" {
			continue
		}
		body := lines[f[0]:f[1]]
		// Index proved direct call arguments in one scan. Do not build the exact
		// occurrence index for functions with no candidate call sites.
		counts, positions := map[string]int{}, map[string]int{}
		for i, line := range body {
			if !strings.Contains(line, " @tj_fn_") {
				continue
			}
			c := escapeDirectCall(line)
			if !strings.HasPrefix(c.name, "tj_fn_") {
				continue
			}
			for p, arg := range c.args {
				if strings.HasPrefix(arg, "ptr %v") && summaries[escapeKey(c.name, p)] {
					name := strings.TrimPrefix(arg, "ptr ")
					counts[name]++
					positions[name] = i
				}
			}
		}
		if len(counts) == 0 {
			continue
		}
		var idx irUseIndex
		indexed := false
		var slots []string
		for i := 2; i < len(body) && len(slots) < 32; i++ {
			s := strings.TrimSpace(body[i])
			at := strings.Index(s, " = call ptr @tj_")
			if at < 3 || !strings.HasPrefix(s, "%v") || !strings.HasSuffix(s, ")") {
				continue
			}
			name := s[:at]
			if counts[name] != 1 || positions[name] <= i || positions[name] >= i+40 {
				continue
			}
			rhs := s[at+3:]
			var init string
			for _, spec := range []struct{ kind, typ string }{{"int", "i64"}, {"float", "double"}, {"bool", "i32"}} {
				p := "call ptr @tj_" + spec.kind + "(" + spec.typ + " "
				if strings.HasPrefix(rhs, p) {
					init = "  call void @tj_scalar_stack_" + spec.kind + "(ptr " + name + ", " + spec.typ + " " + rhs[len(p):]
					break
				}
			}
			if init == "" {
				continue
			}
			expected := 2
			if i+2 < len(body) && escapeRoot(body, i+2, name) {
				expected++
			}
			if !indexed {
				idx = newExactIRUseIndex(strings.Join(body, "\n"))
				indexed = true
			}
			if idx.exact[name] != expected {
				continue
			}
			slots = append(slots, "  "+name+" = alloca [64 x i8], align 16")
			body[i] = init
		}
		if len(slots) > 0 {
			body[1] += "\n" + strings.Join(slots, "\n")
		}
	}
	return strings.Join(lines, "\n")
}
