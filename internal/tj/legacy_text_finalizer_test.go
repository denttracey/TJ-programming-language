package tj

import (
	"fmt"
	"os"
	"runtime"
	"strconv"
	"strings"
	"sync"
	"tjlang/internal/tj/ir"
)

// Historical text finalization is a differential test oracle only.
func init() { legacyReferenceFinalize = gcRootIRWithFacts }

// gcRootIR records all boxed SSA definitions and pointer stores in a
// compiler-owned shadow stack. Each static site has one slot per invocation;
// loop iterations overwrite their own slots. This intentionally retains some
// dead values until a site is reused or its function returns. No collector
// runs inside a native runtime call, or between return and root registration.
// Hoist fixed-size allocas as well: a loop must not consume stack per block.
// Conservative, closed whitelist: only local scalar stack slots, scalar
// arithmetic, branches and returns. No calls, globals, aggregate or pointer
// values. These functions can execute while their caller's roots are parked.
func scalarLeafLine(line string) bool {
	s := strings.TrimSpace(line)
	if s == "" || strings.HasSuffix(s, ":") {
		return !strings.Contains(s, "@")
	}
	if strings.Contains(s, "@") {
		return false
	}
	if strings.HasPrefix(s, "br label %") || strings.HasPrefix(s, "br i1 ") || strings.HasPrefix(s, "ret i64 ") {
		return true
	}
	if strings.HasPrefix(s, "store i64 ") || strings.HasPrefix(s, "store i1 ") {
		return strings.Contains(s, ", ptr %")
	}
	at := strings.Index(s, " = ")
	if at < 0 || !strings.HasPrefix(s, "%") {
		return false
	}
	rhs := s[at+3:]
	if rhs == "alloca i64" || rhs == "alloca i1" {
		return true
	}
	if strings.HasPrefix(rhs, "load i64, ptr %") || strings.HasPrefix(rhs, "load i1, ptr %") {
		return true
	}
	if strings.HasPrefix(rhs, "icmp ") {
		fields := strings.Fields(rhs)
		return len(fields) >= 4 && (fields[2] == "i64" || fields[2] == "i1")
	}
	for _, p := range []string{"add i64 ", "sub i64 ", "mul i64 ", "sdiv i64 ", "srem i64 ", "xor i1 ", "and i1 ", "or i1 ", "zext i1 "} {
		if strings.HasPrefix(rhs, p) {
			return true
		}
	}
	return false
}

// Lock individual runtime operations, not entire TJ functions. The world
// coordinator protects root publication and GC; these guards serialize shared
// mutable objects and legacy runtime subsystems. Fresh immutable allocation
// helpers and constructors can execute concurrently.
func parallelRuntimeCall(line string) bool {
	s := strings.TrimSpace(line)
	if !strings.HasPrefix(s, "call ") {
		at := strings.Index(s, " = call ")
		if at < 0 || !strings.HasPrefix(s, "%") {
			return false
		}
		s = s[at+3:]
	}
	at := strings.Index(s, "@tj_")
	if at < 0 {
		return false
	}
	s = s[at+1:]
	end := strings.IndexByte(s, '(')
	if end < 0 {
		return false
	}
	name := s[:end]
	return parallelRuntimeSymbol(name)
}

// Only calls to these audited single-object helpers bypass the writer lock.
func parallelObjectCall(line string) string { return parallelObjectCallWithText(line, false) }
func parallelObjectCallWithText(line string, fastText bool) string {
	target, ok := nativeCallTarget(line)
	if !ok {
		return ""
	}
	mapped := parallelObjectSymbol(target, fastText)
	if mapped == "" {
		return ""
	}
	return strings.Replace(line, "@"+target+"(", "@"+mapped+"(", 1)
}
func parallelIR(ir string) string {
	var out strings.Builder
	fastText := os.Getenv("TJ_COMPILER_FAST_WRITER") == "1"
	for _, line := range strings.SplitAfter(ir, "\n") {
		if mapped := parallelObjectCallWithText(line, fastText); mapped != "" {
			out.WriteString(mapped)
		} else if parallelRuntimeCall(line) {
			out.WriteString("  call void @tj_rt_lock()\n")
			out.WriteString(line)
			out.WriteString("  call void @tj_rt_unlock()\n")
		} else {
			out.WriteString(line)
		}
		if strings.HasPrefix(line, "source_filename") {
			// Share the ABI declaration table with retained lowering. The
			// historical reference emitter still renders its calls as text.
			if fastText {
				for _, d := range retainedFastParallelDecls {
					fmt.Fprintf(&out, "declare %s @%s(%s)\n", d[1], d[0], strings.Join(d[2:], ", "))
				}
			}
			for _, d := range retainedParallelDecls {
				fmt.Fprintf(&out, "declare %s @%s(%s)\n", d[1], d[0], strings.Join(d[2:], ", "))
			}
		}
	}
	return strings.Replace(out.String(), "define i32 @main(i32 %argc, ptr %argv) {\nentry:\n", "define i32 @main(i32 %argc, ptr %argv) {\nentry:\n  call void @tj_parallel_enable()\n", 1)
}

// scalarRoundTrip eliminates only a freshly allocated immutable scalar whose
// sole non-root use is the immediately following, type-matched unbox/truth.
// Run after root generation: preserve both GC polls and every other root.
// Count textual occurrences throughout the function, including earlier blocks.
// Exact LLVM tokens distinguish %v1 from %v10; every actual use is counted.
func scalarRoundTrip(body string) string {
	return scalarRoundTripIndexed(body, newExactIRUseIndex(body))
}

func scalarRoundTripIndexed(body string, indexUses irUseIndex) string {
	lines := strings.SplitAfter(body, "\n")
	for i := 0; i+5 < len(lines); i++ {
		def := strings.TrimSpace(lines[i])
		at := strings.Index(def, " = call ptr @tj_")
		if at < 3 || !strings.HasPrefix(def, "%v") || !strings.HasSuffix(def, ")") {
			continue
		}
		name := def[:at]
		valid := true
		for _, c := range name[2:] {
			if c < '0' || c > '9' {
				valid = false
			}
		}
		if !valid {
			continue
		}
		rhs := def[at+3:]
		root := strings.TrimSpace(lines[i+1])
		sep := strings.Index(root, " = getelementptr ptr, ptr %tj.gc.roots, i64 ")
		if sep < 0 || !strings.HasPrefix(root, "%tj.gc.r") {
			continue
		}
		if strings.TrimSpace(lines[i+2]) != "store ptr "+name+", ptr "+root[:sep] || strings.TrimSpace(lines[i+3]) != "call void @tj_gc_poll()" || strings.TrimSpace(lines[i+5]) != "call void @tj_gc_poll()" {
			continue
		}
		use := strings.TrimSpace(lines[i+4])
		u := strings.Index(use, " = ")
		if u < 2 || !strings.HasPrefix(use, "%v") {
			continue
		}
		consumer := use[u+3:]
		var value string
		for _, spec := range []struct{ box, typ string }{{"int", "i64"}, {"float", "double"}, {"bool", "i32"}} {
			prefix := "call ptr @tj_" + spec.box + "(" + spec.typ + " "
			if !strings.HasPrefix(rhs, prefix) {
				continue
			}
			arg := rhs[len(prefix) : len(rhs)-1]
			if arg == "" {
				continue
			}
			if spec.box == "bool" {
				if consumer == "call i1 @tj_unbox_bool(ptr "+name+")" || consumer == "call i1 @tj_truth(ptr "+name+")" {
					value = "icmp ne i32 " + arg + ", 0"
				}
			} else if consumer == "call "+spec.typ+" @tj_unbox_"+spec.box+"(ptr "+name+")" {
				value = "select i1 true, " + spec.typ + " " + arg + ", " + spec.typ + " " + arg
			}
		}
		if value == "" || indexUses.exact[name] != 3 {
			continue
		}
		indexUses.rewrite(lines, i, "")
		indexUses.rewrite(lines, i+1, "")
		indexUses.rewrite(lines, i+2, "")
		indexUses.rewrite(lines, i+4, "  "+use[:u]+" = "+value+"\n")
	}
	return strings.Join(lines, "")
}

// compactLocalRoots preserves every SSA/argument/aggregate root. Only direct
// stores to a nonescaping pointer alloca share a root: the shadow slot mirrors
// the current local value on every control-flow path. Loads retain their own
// SSA root. Reject any other address use (including address escapes).
// Unused scalar-roundtrip slots are removed, without changing the frame ABI.
func rootTokenCount(body, name string) int {
	n := 0
	for _, tail := range strings.Split(body, name)[1:] {
		if len(tail) == 0 || !strings.ContainsRune("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789._-$", rune(tail[0])) {
			n++
		}
	}
	return n
}

func compactLocalRoots(allocas, body string) (string, int) {
	return compactLocalRootsIndexed(allocas, body, newExactIRUseIndex(body))
}

func compactLocalRootsIndexed(allocas, body string, indexUses irUseIndex) (string, int) {
	const gep = " = getelementptr ptr, ptr %tj.gc.roots, i64 "
	locals := map[string]bool{}
	for _, line := range strings.Split(allocas, "\n") {
		s := strings.TrimSpace(line)
		if strings.HasSuffix(s, " = alloca ptr") {
			locals[strings.TrimSuffix(s, " = alloca ptr")] = true
		}
	}
	lines := strings.SplitAfter(body, "\n")
	uses, stores := map[string]int{}, map[string]int{}
	destination := func(s string) string {
		at := strings.LastIndex(s, ", ptr ")
		if at < 0 {
			return ""
		}
		return s[at+6:]
	}
	for _, line := range lines {
		s := strings.TrimSpace(line)
		d := destination(s)
		if !locals[d] {
			continue
		}
		if strings.HasPrefix(s, "store ptr ") {
			uses[d]++
			stores[d]++
		} else if strings.Contains(s, " = load ptr, ptr ") {
			uses[d]++
		}
	}
	for d := range locals {
		if stores[d] < 2 || indexUses.exact[d] != uses[d] {
			delete(locals, d)
		}
	}
	count := 0
	slots := map[string]int{}
	for i, line := range lines {
		s := strings.TrimSpace(line)
		at := strings.Index(s, gep)
		if at < 0 || !strings.HasPrefix(s, "%tj.gc.r") {
			continue
		}
		idx := count
		shared := false
		if i > 0 {
			prev := strings.TrimSpace(lines[i-1])
			d := destination(prev)
			if strings.HasPrefix(prev, "store ptr ") && locals[d] {
				if old, ok := slots[d]; ok {
					idx = old
					shared = true
				} else {
					slots[d] = idx
				}
			}
		}
		if !shared {
			count++
		}
		lines[i] = fmt.Sprintf("  %s%s%d\n", s[:at], gep, idx)
	}
	return strings.Join(lines, ""), count
}

func gcRootIR(ir string) (string, error) { return gcRootIRWithConfig(ir, ConfigForLevel("")) }

func gcRootIRWithConfig(text string, cfg CompilerConfig) (string, error) {
	return gcRootIRWithFacts(text, cfg, nil)
}

func gcRootIRWithFacts(ir string, cfg CompilerConfig, facts map[string][]ir.BorrowFact) (string, error) {
	var out strings.Builder

	lines := strings.SplitAfter(ir, "\n")
	hasTasks := cfg.UnifiedRuntime
	for _, line := range lines {
		if strings.HasPrefix(strings.TrimSpace(line), "%") && (strings.Contains(line, " = call ptr @tj_task_spawn(") || strings.Contains(line, " = call ptr @tj_sync_")) {
			hasTasks = true
			break
		}
	}
	workers := compilerRootWorkers()
	if os.Getenv("TJ_COMPILER_WORKER_TRACE") == "1" {
		fmt.Fprintf(os.Stderr, "TJ stage0 root workers=%d\n", workers)
	}
	for i := 0; i < len(lines); {
		if !strings.HasPrefix(lines[i], "define ") {
			out.WriteString(lines[i])
			if strings.HasPrefix(lines[i], "source_filename") {
				out.WriteString("declare void @tj_gc_enter(ptr, ptr, i64)\ndeclare void @tj_gc_leave(ptr)\ndeclare void @tj_gc_poll()\ndeclare void @tj_scalar_enter()\ndeclare void @tj_scalar_leave()\ndeclare void @tj_scalar_stack_int(ptr, i64)\ndeclare void @tj_scalar_stack_float(ptr, double)\ndeclare void @tj_scalar_stack_bool(ptr, i32)\n")
			}
			i++
			continue
		}
		jobs := [][]string{}
		for len(jobs) < workers*4 && i < len(lines) && strings.HasPrefix(lines[i], "define ") {
			start := i
			for i < len(lines) && strings.TrimSpace(lines[i]) != "}" {
				i++
			}
			if i == len(lines) {
				return "", fmt.Errorf("TJ LLVM generator: unterminated function: %s", strings.TrimSpace(lines[start]))
			}
			i++
			jobs = append(jobs, lines[start:i])
		}
		results := make([]string, len(jobs))
		errs := make([]error, len(jobs))
		if workers == 1 {
			for j, job := range jobs {
				results[j], errs[j] = gcRootFunction(job, cfg, hasTasks)
			}
		} else {
			var wg sync.WaitGroup
			for w := 0; w < workers && w < len(jobs); w++ {
				wg.Add(1)
				go func(w int) {
					defer wg.Done()
					for j := w; j < len(jobs); j += workers {
						results[j], errs[j] = gcRootFunction(jobs[j], cfg, hasTasks)
					}
				}(w)
			}
			wg.Wait()
		}
		for j, r := range results {
			if errs[j] != nil {
				return "", errs[j]
			}
			out.WriteString(r)
		}
	}
	result := out.String()
	if cfg.Escape && cfg.Optimize && cfg.StackBoxes {
		result = interproceduralEscapeIRWithFacts(result, facts)
	}
	result = nativeErrorEdges(result)
	if hasTasks {
		return parallelIR(result), nil
	}
	return result, nil
}

// Legacy text finalization uses conservative memory admission; the retained
// backend has a separate measured workload-aware policy.
const (
	rootWorkerLimit            = 8
	rootWorkerDefaultBudgetMiB = 512
	rootWorkerCoordinatorMiB   = 128
	rootWorkerLaneMiB          = 128
)

func compilerRootWorkers() int {
	setting := os.Getenv("TJ_COMPILER_WORKERS")
	if setting == "" || setting == "1" {
		return 1
	}
	n := runtime.GOMAXPROCS(0)
	if setting != "auto" {
		v, e := strconv.Atoi(setting)
		if e != nil || v < 1 {
			return 1
		}
		if v < n {
			n = v
		}
	}
	if n > rootWorkerLimit {
		n = rootWorkerLimit
	}
	budget := rootWorkerDefaultBudgetMiB
	if v, e := strconv.Atoi(os.Getenv("TJ_COMPILER_MEMORY_BUDGET_MB")); e == nil && v >= 0 {
		budget = v
	}
	allowed := (budget - rootWorkerCoordinatorMiB) / rootWorkerLaneMiB
	if allowed < 1 {
		allowed = 1
	}
	if n > allowed {
		n = allowed
	}
	return n
}

// Match parameter types independently from names; reject unrecognized shapes.
// This is the legacy emitter, not the strict retained typed pipeline.
func scalarLeafSignature(header string) bool {
	rest, ok := strings.CutPrefix(strings.TrimSpace(header), "define i64 @tj_fn_")
	if !ok {
		return false
	}
	_, rest, ok = strings.Cut(rest, "(")
	if !ok {
		return false
	}
	params, tail, ok := strings.Cut(rest, ")")
	if !ok || strings.TrimSpace(tail) != "{" {
		return false
	}
	if strings.TrimSpace(params) == "" {
		return true
	}
	for _, p := range strings.Split(params, ",") {
		fields := strings.Fields(p)
		if len(fields) != 2 || !strings.HasPrefix(fields[1], "%") {
			return false
		}
		switch fields[0] {
		case "i64", "i1", "double":
		default:
			return false
		}
	}
	return true
}
func gcRootFunction(lines []string, cfg CompilerConfig, hasTasks bool) (string, error) {
	if len(lines) < 3 || strings.TrimSpace(lines[len(lines)-1]) != "}" {
		return "", fmt.Errorf("TJ LLVM generator: incomplete function")
	}
	var out strings.Builder
	i := 0
	scalar := scalarLeafSignature(lines[i])
	if scalar {
		for j := i + 1; j < len(lines) && strings.TrimSpace(lines[j]) != "}"; j++ {
			if !scalarLeafLine(lines[j]) {
				scalar = false
				break
			}
		}
	}
	out.WriteString(lines[i])
	i++
	if strings.TrimSpace(lines[i]) != "entry:" {
		return "", fmt.Errorf("TJ LLVM generator: expected function entry: %s", strings.TrimSpace(lines[0]))
	}
	out.WriteString(lines[i])
	// Structured managed lowering already emitted and verified its shadow frame.
	if i+1 < len(lines) && strings.TrimSpace(lines[i+1]) == "; TJ structured body" {
		for i++; i < len(lines); i++ {
			out.WriteString(lines[i])
			if strings.TrimSpace(lines[i]) == "}" {
				break
			}
		}
		return out.String(), nil
	}
	var allocas, body strings.Builder
	count := 0
	root := func(value string) {
		fmt.Fprintf(&body, "  %%tj.gc.r%d = getelementptr ptr, ptr %%tj.gc.roots, i64 %d\n  store ptr %s, ptr %%tj.gc.r%d\n", count, count, value, count)
		count++
	}
	for i++; i < len(lines) && strings.TrimSpace(lines[i]) != "}"; i++ {
		line := lines[i]
		s := strings.TrimSpace(line)
		if strings.Contains(s, " = alloca ") {
			allocas.WriteString(line)
			continue
		}
		if strings.HasPrefix(s, "ret ") {
			if scalar {
				if hasTasks {
					body.WriteString("  call void @tj_scalar_leave()\n")
				}
			} else {
				body.WriteString("  call void @tj_gc_leave(ptr %tj.gc.frame)\n")
			}
		}
		body.WriteString(line)
		if hasTasks && !scalar && strings.HasSuffix(s, ":") && (strings.HasPrefix(s, "while.cond.") || strings.HasPrefix(s, "for.cond.")) {
			body.WriteString("  call void @tj_gc_poll()\n")
		}
		if strings.HasPrefix(s, "store ptr ") {
			value := strings.TrimPrefix(s, "store ptr ")
			root(value[:strings.Index(value, ",")])
		}
		if at := strings.Index(s, " = "); at >= 0 {
			rhs := s[at+3:]
			if strings.HasPrefix(rhs, "call ptr ") || strings.HasPrefix(rhs, "load ptr,") {
				root(s[:at])
			}
			if strings.HasPrefix(rhs, "call ") {
				body.WriteString("  call void @tj_gc_poll()\n")
			}
		} else if strings.HasPrefix(s, "call ") && s != "call void @tj_gc_poll()" {
			body.WriteString("  call void @tj_gc_poll()\n")
		}
	}
	text := body.String()
	var index irUseIndex
	optimize := cfg.Optimize && !scalar
	roots := cfg.CompactRoots && !scalar
	if optimize || roots {
		index = newExactIRUseIndex(text)
	}
	if optimize {
		text = scalarRoundTripIndexed(text, index)
		if cfg.ScalarReplace {
			text = replaceFreshArrayReadIndexed(allocas.String(), text, index)
		}
		if cfg.StackBoxes {
			var slots string
			slots, text = stackBoxesIndexed(text, index)
			allocas.WriteString(slots)
		}
	}
	if roots {
		text, count = compactLocalRootsIndexed(allocas.String(), text, index)
		if cfg.RootLiveness {
			text = localRootLivenessIndexed(allocas.String(), text, index)
		}
	}
	n := count
	if n == 0 {
		n = 1
	}
	out.WriteString(allocas.String())
	if scalar {
		if hasTasks {
			out.WriteString("  call void @tj_scalar_enter()\n")
		}
	} else {
		fmt.Fprintf(&out, "  %%tj.gc.frame = alloca [3 x ptr]\n  %%tj.gc.roots = alloca [%d x ptr]\n  store [%d x ptr] zeroinitializer, ptr %%tj.gc.roots\n  call void @tj_gc_enter(ptr %%tj.gc.frame, ptr %%tj.gc.roots, i64 %d)\n", n, n, count)
	}
	out.WriteString(text)
	out.WriteString(lines[i])
	return out.String(), nil
}
