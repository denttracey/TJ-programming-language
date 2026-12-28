package tj

import (
	"fmt"
	"regexp"
	"strings"
)

// All unclassified calls are conservatively fallible. This includes user
// calls, indirect dispatch, and typed runtime accessors. Never check an error
// while a writer gate is held: run this pass before parallel ABI wrapping.
// A blank callee means an indirect or otherwise unclassified call.
func nativeCallTarget(line string) (string, bool) {
	s := strings.TrimSpace(line)
	if i := strings.Index(s, " = call "); i >= 0 && strings.HasPrefix(s, "%") {
		s = s[i+3:]
	}
	if !strings.HasPrefix(s, "call ") {
		return "", false
	}
	i := strings.Index(s, "@")
	if i < 0 || strings.Contains(s[:i], "(") || strings.Contains(s[:i], "%") {
		return "", true
	}
	rest := s[i+1:]
	j := strings.IndexByte(rest, '(')
	if j < 0 {
		return "", true
	}
	return rest[:j], true
}
func nativeCallMayThrow(line string) bool {
	target, call := nativeCallTarget(line)
	if !call {
		return false
	}
	if throws, ok := builtinFallibility[target]; ok {
		return throws
	}
	return true
}
func nativeFunctionName(line string) string {
	if !strings.HasPrefix(line, "define ") {
		return ""
	}
	i := strings.IndexByte(line, '@')
	if i < 0 {
		return ""
	}
	rest := line[i+1:]
	j := strings.IndexByte(rest, '(')
	if j < 0 {
		return ""
	}
	return rest[:j]
}

// Least fixed point: seed any function that may set the pending error via
// runtime/external/indirect calls, then propagate to all direct callers.
// A recursive component is no-throw only if no member reaches a seed.
// Local catch edges remain untouched; caught effects are overapproximated.
func nativeFunctionEffects(lines []string) map[string]bool {
	effects := map[string]bool{}
	reverse := map[string][]string{}
	for _, line := range lines {
		if name := nativeFunctionName(line); name != "" {
			effects[name] = false
		}
	}
	queue := []string{}
	owner := ""
	for _, line := range lines {
		if name := nativeFunctionName(line); name != "" {
			owner = name
			continue
		}
		if line == "}" {
			owner = ""
			continue
		}
		if owner == "" || !strings.Contains(line, "call ") {
			continue
		}
		target, isCall := nativeCallTarget(line)
		if !isCall {
			continue
		}
		if _, ok := effects[target]; ok {
			reverse[target] = append(reverse[target], owner)
			continue
		}
		if nativeCallMayThrow(line) && !effects[owner] {
			effects[owner] = true
			queue = append(queue, owner)
		}
	}
	for i := 0; i < len(queue); i++ {
		for _, caller := range reverse[queue[i]] {
			if !effects[caller] {
				effects[caller] = true
				queue = append(queue, caller)
			}
		}
	}
	return effects
}
func nativeCallEffect(line string, effects map[string]bool) bool {
	if !strings.Contains(line, "call ") {
		return false
	}
	target, call := nativeCallTarget(line)
	if !call {
		return false
	}
	if effect, ok := effects[target]; ok {
		return effect
	}
	return nativeCallMayThrow(line)
}

var phiPredecessor = regexp.MustCompile(`, %([A-Za-z0-9_.]+)\s*\]`)

func nativeErrorEdges(ir string) string {
	var out strings.Builder
	lines := strings.Split(ir, "\n")
	effects := nativeFunctionEffects(lines)
	for i := 0; i < len(lines); {
		if !strings.HasPrefix(lines[i], "define ") {
			out.WriteString(lines[i])
			if strings.HasPrefix(lines[i], "source_filename") {
				out.WriteString("\ndeclare void @tj_check_array_bounds(i64, i64)")
			}
			if i+1 < len(lines) {
				out.WriteByte('\n')
			}
			i++
			continue
		}
		start := i
		for i < len(lines) && lines[i] != "}" {
			i++
		}
		if i == len(lines) {
			panic("unterminated native function")
		}
		f := lines[start:i]
		i++
		header := strings.Fields(f[0])
		ret := header[1]
		if ret == "internal" {
			ret = header[2]
		}
		main := strings.Contains(f[0], "@main(")
		cleanup := ""
		for _, l := range f {
			t := strings.TrimSpace(l)
			if strings.HasPrefix(t, "call void @tj_gc_leave(") || t == "call void @tj_scalar_leave()" || t == "; TJ scalar region leave" {
				cleanup = t
				break
			}
		}
		var body []string
		block := "entry"
		edges := map[string]string{}
		n := 0
		for j, l := range f {
			body = append(body, l)
			if !strings.HasPrefix(l, " ") && strings.HasSuffix(l, ":") {
				block = strings.TrimSuffix(l, ":")
			}
			if !nativeCallEffect(l, effects) {
				continue
			}
			// Existing local catch edges (or main's explicit error branch) take priority.
			checked := false
			for k := j + 1; k < len(f); k++ {
				t := strings.TrimSpace(f[k])
				if strings.Contains(t, " = call i1 @tj_has_error()") {
					checked = true
					break
				}
				if strings.HasSuffix(t, ":") || strings.HasPrefix(t, "br ") || strings.HasPrefix(t, "ret ") || nativeCallMayThrow(t) {
					break
				}
			}
			if checked {
				continue
			}
			n++
			label := fmt.Sprintf("tj.error.cont.%d", n)
			v := fmt.Sprintf("%%tj.error.flag.%d", n)
			body = append(body, "  "+v+" = call i1 @tj_has_error()", "  br i1 "+v+", label %tj.error.propagate, label %"+label, label+":")
			edges[block] = label
		}
		for _, l := range body {
			if strings.Contains(l, " = phi ") {
				l = phiPredecessor.ReplaceAllStringFunc(l, func(m string) string {
					key := phiPredecessor.FindStringSubmatch(m)[1]
					if v, ok := edges[key]; ok {
						return ", %" + v + " ]"
					}
					return m
				})
			}
			out.WriteString(l + "\n")
		}
		if n > 0 {
			out.WriteString("tj.error.propagate:\n")
			if main {
				out.WriteString("  call void @tj_report_error()\n")
			}
			if cleanup != "" {
				out.WriteString("  " + cleanup + "\n")
			}
			value := "0"
			if ret == "ptr" {
				value = "null"
			} else if ret == "double" {
				value = "0.0"
			} else if main {
				value = "1"
			}
			if ret == "void" {
				out.WriteString("  ret void\n")
			} else {
				fmt.Fprintf(&out, "  ret %s %s\n", ret, value)
			}
		}
		out.WriteString("}\n")
	}
	return out.String()
}
