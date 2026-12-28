package tj

import (
	"strings"
)

// stackBoxConsumer is a closed, audited noncapturing call summary. These
// helpers only read scalar payloads; binary/unary return fresh managed values.
// No aggregate, user call, publication, identity or alias use is accepted.
func stackBoxConsumer(line, name string) bool {
	s := strings.TrimSpace(line)
	at := strings.Index(s, " = call ")
	if at < 0 || !strings.HasSuffix(s, ")") {
		return false
	}
	rhs := s[at+3:]
	for _, call := range []string{"call i64 @tj_unbox_int", "call double @tj_unbox_float", "call i1 @tj_unbox_bool", "call i1 @tj_truth"} {
		if rhs == call+"(ptr "+name+")" {
			return true
		}
	}
	for _, spec := range []struct {
		prefix string
		arity  int
	}{{"call ptr @tj_binary(", 3}, {"call ptr @tj_unary(", 2}, {"call ptr @tj_index(", 2}, {"call i64 @tj_index_int(", 2}, {"call double @tj_index_float(", 2}, {"call i1 @tj_index_bool(", 2}} {
		if !strings.HasPrefix(rhs, spec.prefix) {
			continue
		}
		args := strings.Split(rhs[len(spec.prefix):len(rhs)-1], ", ")
		if len(args) != spec.arity {
			return false
		}
		for _, arg := range args[1:] {
			if arg == "ptr "+name {
				return true
			}
		}
	}
	return false
}

// stackBoxes promotes only reference-free immutable boxes with a single
// audited direct consumer. The entire function is searched for other uses.
// Slots are entry allocas, bounded to 32 per function, never GC roots.
func stackBoxes(body string) (string, string) {
	return stackBoxesIndexed(body, newExactIRUseIndex(body))
}

func stackBoxesIndexed(body string, indexUses irUseIndex) (string, string) {
	lines := strings.SplitAfter(body, "\n")
	var slots strings.Builder
	count := 0
	for i := 0; i+2 < len(lines) && count < 32; i++ {
		s := strings.TrimSpace(lines[i])
		at := strings.Index(s, " = call ptr @tj_")
		if at < 3 || !strings.HasPrefix(s, "%v") || !strings.HasSuffix(s, ")") {
			continue
		}
		name := s[:at]
		rhs := s[at+3:]
		root := strings.TrimSpace(lines[i+1])
		sep := strings.Index(root, " = getelementptr ptr, ptr %tj.gc.roots, i64 ")
		if sep < 0 || !strings.HasPrefix(root, "%tj.gc.r") || strings.TrimSpace(lines[i+2]) != "store ptr "+name+", ptr "+root[:sep] {
			continue
		}
		var init string
		for _, spec := range []struct{ kind, typ string }{{"int", "i64"}, {"float", "double"}, {"bool", "i32"}} {
			prefix := "call ptr @tj_" + spec.kind + "(" + spec.typ + " "
			if strings.HasPrefix(rhs, prefix) {
				init = "  call void @tj_scalar_stack_" + spec.kind + "(ptr " + name + ", " + spec.typ + " " + rhs[len(prefix):] + "\n"
				break
			}
		}
		if init == "" {
			continue
		}
		consumer := false
		for j := i + 3; j < len(lines) && j < i+40; j++ {
			if strings.Contains(lines[j], name) && stackBoxConsumer(lines[j], name) {
				consumer = true
				break
			}
		}
		if !consumer || indexUses.exact[name] != 3 {
			continue
		}
		slots.WriteString("  " + name + " = alloca [64 x i8], align 16\n")
		indexUses.rewrite(lines, i, init)
		indexUses.rewrite(lines, i+1, "")
		indexUses.rewrite(lines, i+2, "")
		count++
	}
	return slots.String(), strings.Join(lines, "")
}
