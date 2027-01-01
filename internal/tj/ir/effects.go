package ir

import (
	"fmt"
	"strings"
)

// ParameterEffects describe accesses through an argument, not a proof of
// disjointness from other arguments or concurrent writers. Field names cover
// their entire reachable subtree; '*' denotes unknown/collection fields.
// Retain means heap storage/publication (even a local heap container).
// ReturnPath describes a possible returned alias/reachable reference: "-"
// is the parameter itself, a field is a subtree, "*" is ambiguous.
type ParameterEffects struct {
	Reads, Writes []string
	Retain        bool
	ReturnPath    string
}
type FunctionEffects struct {
	Name   string
	Params []ParameterEffects
	Opaque bool
}
type ModuleEffects struct {
	Functions  []FunctionEffects
	Components [][]int // callee-first SCC order, indices into Functions
	Edges      [][]int
}

func effectAdd(set *[]string, field string) bool {
	for _, v := range *set {
		if v == field {
			return false
		}
	}
	*set = append(*set, field)
	return true
}
func effectPath(origin, field string) string {
	if origin == "-" {
		return field
	}
	return origin
}
func effectMerge(a, b string) string {
	if a == "" {
		return b
	}
	if b == "" || a == b {
		return a
	}
	return "*"
}

// Iterative Kosaraju. The first traversal produces finish order; traversing
// reverse edges in reverse finish order produces caller-first SCCs.
func effectComponents(edges [][]int) [][]int {
	n := len(edges)
	rev := make([][]int, n)
	for i, es := range edges {
		for _, j := range es {
			rev[j] = append(rev[j], i)
		}
	}
	seen := make([]bool, n)
	order := []int{}
	type frame struct{ node, next int }
	for i := 0; i < n; i++ {
		if seen[i] {
			continue
		}
		seen[i] = true
		stack := []frame{{i, 0}}
		for len(stack) > 0 {
			k := len(stack) - 1
			f := &stack[k]
			if f.next < len(edges[f.node]) {
				j := edges[f.node][f.next]
				f.next++
				if !seen[j] {
					seen[j] = true
					stack = append(stack, frame{j, 0})
				}
			} else {
				order = append(order, f.node)
				stack = stack[:k]
			}
		}
	}
	seen = make([]bool, n)
	groups := [][]int{}
	for oi := len(order) - 1; oi >= 0; oi-- {
		i := order[oi]
		if seen[i] {
			continue
		}
		seen[i] = true
		stack := []int{i}
		group := []int{}
		for len(stack) > 0 {
			k := len(stack) - 1
			j := stack[k]
			stack = stack[:k]
			group = append(group, j)
			for _, p := range rev[j] {
				if !seen[p] {
					seen[p] = true
					stack = append(stack, p)
				}
			}
		}
		groups = append(groups, group)
	}
	for i, j := 0, len(groups)-1; i < j; i, j = i+1, j-1 {
		groups[i], groups[j] = groups[j], groups[i]
	}
	return groups
}

// AnalyzeEffects accepts only verified, closed-world structured bodies. Calls
// to missing bodies, methods and class initialization are opaque. The caller
// must not use the output to promote heap objects without a tracing/ABI proof.
func AnalyzeEffects(functions []*Function) (ModuleEffects, error) {
	m := ModuleEffects{Functions: make([]FunctionEffects, len(functions)), Edges: make([][]int, len(functions))}
	names := map[string]int{}
	for i, f := range functions {
		if err := f.VerifyFast(); err != nil {
			return m, err
		}
		if _, ok := names[f.Name]; ok {
			return m, fmt.Errorf("duplicate effect function %s", f.Name)
		}
		names[f.Name] = i
		m.Functions[i] = FunctionEffects{Name: f.Name, Params: make([]ParameterEffects, f.ParamCount())}
	}
	for i, f := range functions {
		seen := map[int]bool{}
		for _, b := range f.Blocks {
			for _, in := range b.Instructions {
				switch in.Op {
				case RuntimeCall, Widen, Unbox, RawPacked, StringBinary, DynamicEq, TaskSpawn, FFIHandler, ErrorPending, TakeError, RaiseError, TypeCast, MethodCall, ClassInit, RootLoad, RootStore:
					m.Functions[i].Opaque = true
				case Call:
					j, ok := names[in.Literal]
					if !ok {
						m.Functions[i].Opaque = true
						continue
					}
					sig := f.Signatures[in.Literal]
					target := functions[j]
					if sig.Result() != target.Result() || sig.ParamCount() != target.ParamCount() {
						return m, fmt.Errorf("inconsistent effect signature for %s", in.Literal)
					}
					for k, t := range sig.Params() {
						if t != target.Param(k) {
							return m, fmt.Errorf("inconsistent effect signature for %s", in.Literal)
						}
					}
					if !seen[j] {
						m.Edges[i] = append(m.Edges[i], j)
						seen[j] = true
					}
				}
			}
		}
	}
	m.Components = effectComponents(m.Edges)
	for _, group := range m.Components {
		changed := true
		for changed {
			changed = false
			for _, i := range group {
				f := functions[i]
				s := &m.Functions[i]
				for _, j := range m.Edges[i] {
					if m.Functions[j].Opaque && !s.Opaque {
						s.Opaque = true
						changed = true
					}
				}
				for p, t := range f.Params() {
					if !ManagedType(t) {
						continue
					}
					if effectParameter(f, p, &s.Params[p], m.Functions, names, s.Opaque) {
						changed = true
					}
				}
			}
		}
	}
	return m, nil
}
func effectParameter(f *Function, p int, out *ParameterEffects, summaries []FunctionEffects, names map[string]int, opaque bool) bool {
	changed := false
	addRead := func(path string) {
		if effectAdd(&out.Reads, path) {
			changed = true
		}
	}
	addWrite := func(path string) {
		if effectAdd(&out.Writes, path) {
			changed = true
		}
	}
	retain := func() {
		if !out.Retain {
			out.Retain = true
			changed = true
		}
		// Once a reference is stored in an arbitrary heap container,
		// accesses through other heap paths cannot be distinguished here.
		addRead("*")
		addWrite("*")
	}
	returned := func(path string) {
		next := effectMerge(out.ReturnPath, path)
		if next != out.ReturnPath {
			out.ReturnPath = next
			changed = true
		}
	}
	if opaque {
		addRead("*")
		addWrite("*")
		retain()
		if ManagedType(f.Result()) {
			returned("*")
		}
		return changed
	}
	origins := make([]string, int(f.Next))
	origins[p] = "-"
	again := true
	for again {
		again = false
		for _, b := range f.Blocks {
			for _, in := range b.Instructions {
				get := func(i int) string { return origins[in.Args[i]] }
				mark := func(v string) {
					if !ManagedType(in.Type()) || v == "" {
						return
					}
					old := origins[in.ID]
					n := effectMerge(old, v)
					if n != old {
						origins[in.ID] = n
						again = true
					}
				}
				switch in.Op {
				case FieldRead, MapRead, ArrayRead:
					field := in.Literal
					if in.Op != FieldRead {
						field = "*"
					}
					if o := get(0); o != "" {
						path := effectPath(o, field)
						addRead(path)
						mark(path)
					}
					if in.Op != FieldRead && get(1) != "" {
						addRead(effectPath(get(1), "*"))
						mark("*")
					}
					// A captured argument may have been placed in any reachable container.
					if out.Retain {
						mark("*")
					}
				case FieldWrite, ScalarFieldWrite, MapWrite, ArrayWrite:
					field := in.Literal
					if in.Op != FieldWrite && in.Op != ScalarFieldWrite {
						field = "*"
					}
					if o := get(0); o != "" {
						addWrite(effectPath(o, field))
					}
					if in.Op != FieldWrite && in.Op != ScalarFieldWrite && get(1) != "" {
						addRead(effectPath(get(1), "*"))
					}
					for _, a := range in.Args[1:] {
						if origins[a] != "" {
							if !out.Retain {
								again = true
							}
							retain()
						}
					}
				case ObjectNew, ScalarObjectNew, ClassNew, ArrayNew, MapNew:
					for _, a := range in.Args {
						if origins[a] != "" {
							if !out.Retain {
								again = true
							}
							retain()
							mark("*")
						}
					}
				case Call:
					j := names[in.Literal]
					callee := summaries[j]
					for a, v := range in.Args {
						o := origins[v]
						if o == "" {
							continue
						}
						e := callee.Params[a]
						for _, field := range e.Reads {
							addRead(effectPath(o, field))
						}
						for _, field := range e.Writes {
							addWrite(effectPath(o, field))
						}
						if e.Retain {
							if !out.Retain {
								again = true
							}
							retain()
						}
						if e.ReturnPath != "" {
							mark(effectPath(o, e.ReturnPath))
						}
					}
					if out.Retain {
						mark("*")
					}
				}
			}
			if b.End.Kind == "ret" && ManagedType(f.Result()) {
				if out.Retain {
					returned("*")
				} else {
					returned(origins[b.End.Value])
				}
			}
		}
	}
	return changed
}

// ReportLines is a diagnostic interface, intentionally independent of LLVM.
func (m ModuleEffects) ReportLines() []string {
	lines := []string{}
	for _, group := range m.Components {
		names := []string{}
		for _, i := range group {
			names = append(names, m.Functions[i].Name)
		}
		lines = append(lines, "TJ effects SCC: "+strings.Join(names, ","))
	}
	for n, f := range m.Functions {
		for _, j := range m.Edges[n] {
			lines = append(lines, "TJ effects call: "+f.Name+" -> "+m.Functions[j].Name)
		}
		lines = append(lines, fmt.Sprintf("TJ effects function: %s opaque=%t", f.Name, f.Opaque))
		for i, p := range f.Params {
			lines = append(lines, fmt.Sprintf("TJ effects param: %s %d reads=%s writes=%s retain=%t return=%s", f.Name, i, strings.Join(p.Reads, ","), strings.Join(p.Writes, ","), p.Retain, p.ReturnPath))
		}
	}
	return lines
}
