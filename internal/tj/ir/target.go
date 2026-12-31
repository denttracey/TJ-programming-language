package ir

import (
	"fmt"
	"strconv"
	"strings"
)

// TargetBody retains closed instruction shapes and operands, not LLVM lines.
// Calls and phis have independently addressable targets and predecessors.
// The reference sink formats immediately and remains available for ablations.
type TargetArg struct{ Type, Value string }
type TargetRecord struct {
	Kind                 int
	Fields               []string
	Result, Type, Target string
	Args                 []TargetArg
}

const (
	TargetCall  = canonicalCall
	TargetPhi   = canonicalPhi
	TargetLabel = canonicalLabel
)

type TargetBody struct {
	Retained       bool
	ScalarPollLeaf bool
	Records        []TargetRecord
	text           strings.Builder
}

func (b *TargetBody) add(r TargetRecord) {
	if b.Retained {
		b.Records = append(b.Records, r)
	} else {
		r.Render(&b.text, nil)
	}
}
func (b *TargetBody) Emit(kind int, fields ...string) {
	b.add(TargetRecord{Kind: kind, Fields: fields})
}
func (b *TargetBody) Call(result, typ, target string, args ...TargetArg) {
	b.add(TargetRecord{Kind: TargetCall, Result: result, Type: typ, Target: target, Args: args})
}
func (b *TargetBody) Phi(result, typ string, args []TargetArg) {
	b.add(TargetRecord{Kind: TargetPhi, Result: result, Type: typ, Args: args})
}
func (b *TargetBody) Label(name string) { b.add(TargetRecord{Kind: TargetLabel, Target: name}) }
func (b *TargetBody) String() string {
	if !b.Retained {
		return b.text.String()
	}
	var w strings.Builder
	for _, r := range b.Records {
		r.Render(&w, nil)
	}
	return w.String()
}
func (r TargetRecord) Render(w *strings.Builder, edges map[string]string) {
	r.canonical().render(w, edges)
}
func (b *TargetBody) Ret(typ, value string) { b.Emit(canonicalRet, typ, value) }
func (b *TargetBody) Br(label string)       { b.Emit(canonicalBranch, label) }

// Separate branch labels are retained for generated module wrappers.
func (b *TargetBody) Cond(value, yes, no string) { b.Emit(canonicalCond, value, yes, no) }
func (b *TargetBody) RootFrame(n int) {
	if n < 1 {
		panic("invalid root frame")
	}
	b.Emit(canonicalAlloca, "%sir.gc.frame", "[3 x ptr]")
	b.Emit(canonicalAlloca, "%sir.gc.roots", targetArray(n, "ptr"))
	b.Emit(canonicalStore, targetArray(n, "ptr"), "zeroinitializer", "%sir.gc.roots")
	b.Call("", "void", "tj_gc_enter", TargetArg{"ptr", "%sir.gc.frame"}, TargetArg{"ptr", "%sir.gc.roots"}, TargetArg{"i64", strconv.Itoa(n)})
}
func (b *TargetBody) RootValue(v string) {
	b.Emit(canonicalGEP, targetRoot(0), "", "ptr", "%sir.gc.roots", "i64", "0")
	b.Emit(canonicalStore, "ptr", v, targetRoot(0))
}
func (r TargetRecord) Terminator() bool {
	return r.Kind == canonicalRet || r.Kind == canonicalBranch || r.Kind == canonicalCond
}
func (r TargetRecord) ScalarEnter() bool {
	return r.Kind == canonicalComment && len(r.Fields) == 1 && r.Fields[0] == "; TJ scalar region enter"
}
func (r TargetRecord) ScalarLeave() bool {
	return r.Kind == canonicalComment && len(r.Fields) == 1 && r.Fields[0] == "; TJ scalar region leave"
}
func (r TargetRecord) ScalarFrameSetup() bool {
	return (r.Kind == canonicalAlloca && len(r.Fields) == 2 && (r.Fields[0] == "%sir.gc.frame" || r.Fields[0] == "%sir.gc.roots")) ||
		(r.Kind == canonicalStore && len(r.Fields) == 3 && r.Fields[2] == "%sir.gc.roots")
}
func (f *Function) targetScalarLeaf() bool {
	return f.targetScalarLeafAllowPoll(false)
}
func (f *Function) targetScalarLeafAllowPoll(allowPoll bool) bool {
	if f.Result() != Int {
		return false
	}
	types := make([]Type, f.Next)
	constants := make([]string, f.Next)
	copy(types, f.Params())
	for _, t := range f.Params() {
		if ManagedType(t) {
			return false
		}
	}
	for _, b := range f.Blocks {
		for _, in := range b.Instructions {
			types[in.ID] = in.Type()
			if in.Op == Const {
				constants[in.ID] = in.Literal
			}
		}
	}
	for _, b := range f.Blocks {
		for _, in := range b.Instructions {
			switch in.Op {
			case Poll:
				if !allowPoll {
					return false
				}
			case Const:
				continue
			case Alloca:
				if in.Type() != StackInt && in.Type() != StackBool {
					return false
				}
			case Load:
				if in.Type() != Int && in.Type() != Bool {
					return false
				}
			case Store:
				if t := types[in.Args[1]]; t != Int && t != Bool {
					return false
				}
			case Eq, Ne, Lt, Le, Gt, Ge:
				if types[in.Args[0]] == Float {
					return false
				}
			case Not:
				if in.Type() != Bool {
					return false
				}
			case Add, Sub, Mul, Neg, Div, Rem, BitAnd, BitOr, BitXor, Shl, AShr:
				if in.Type() != Int {
					return false
				}
				if in.Op == Div || in.Op == Rem {
					n, e := strconv.ParseInt(constants[in.Args[1]], 10, 64)
					if e != nil || n == 0 || n == -1 {
						return false
					}
				}
			default:
				return false
			}
		}
	}
	return true
}

func (b *TargetBody) Verify() error {
	if !b.Retained {
		return fmt.Errorf("body is not retained")
	}
	labels := map[string]bool{"entry": true}
	terminated := false
	// Writer guards in retained target IR are closed, single-call regions.
	// Verify the record stream, never the rendered LLVM spelling.
	guard := 0
	for i, r := range b.Records {
		if guard != 0 && r.Kind != TargetCall {
			return fmt.Errorf("writer guard crosses a non-call instruction at %d", i)
		}
		if r.Kind == TargetCall {
			switch r.Target {
			case "tj_rt_lock":
				if guard != 0 || r.Type != "void" || r.Result != "" || len(r.Args) != 0 {
					return fmt.Errorf("invalid writer lock at %d", i)
				}
				guard = 1
			case "tj_rt_unlock":
				if guard != 2 || r.Type != "void" || r.Result != "" || len(r.Args) != 0 {
					return fmt.Errorf("invalid writer unlock at %d", i)
				}
				guard = 0
			default:
				if guard != 0 {
					if guard != 1 || !strings.HasPrefix(r.Target, "tj_") || strings.HasPrefix(r.Target, "tj_gc_") || strings.HasPrefix(r.Target, "tj_scalar_") || strings.HasPrefix(r.Target, "tj_fn_") || strings.HasPrefix(r.Target, "tj_method_") {
						return fmt.Errorf("invalid guarded call at %d", i)
					}
					guard = 2
				}
			}
		}
		if r.Kind == TargetLabel {
			if !terminated || r.Target == "" || labels[r.Target] {
				return fmt.Errorf("invalid block at %d", i)
			}
			labels[r.Target] = true
			terminated = false
			continue
		}
		if terminated {
			return fmt.Errorf("instruction after terminator at %d", i)
		}
		if r.Kind == TargetCall {
			if r.Target == "" || r.Type == "" {
				return fmt.Errorf("invalid call at %d", i)
			}
			for _, a := range r.Args {
				if a.Type == "" || a.Value == "" {
					return fmt.Errorf("invalid operand at %d", i)
				}
			}
		} else if r.Kind == TargetPhi {
			if len(r.Args) == 0 || r.Result == "" || r.Type == "" {
				return fmt.Errorf("invalid phi at %d", i)
			}
		} else if !canonicalShape(r.Kind, len(r.Fields)) {
			return fmt.Errorf("invalid instruction shape at %d", i)

		}
		terminated = r.Terminator()
	}
	if !terminated {
		return fmt.Errorf("unterminated final block")
	}
	preds := map[string]map[string]bool{}
	block := "entry"
	for _, r := range b.Records {
		if r.Kind == TargetLabel {
			block = r.Target
			continue
		}
		targets := []string{}
		switch r.Kind {
		case canonicalBranch:
			targets = append(targets, r.Fields[0])
		case canonicalCond:
			targets = append(targets, r.Fields[1:]...)
		}
		for _, target := range targets {
			if !labels[target] {
				return fmt.Errorf("unknown branch destination")
			}
			if preds[target] == nil {
				preds[target] = map[string]bool{}
			}
			preds[target][block] = true
		}
	}
	block = "entry"
	for _, r := range b.Records {
		if r.Kind == TargetLabel {
			block = r.Target
			continue
		}
		if r.Kind != TargetPhi {
			continue
		}
		seen := map[string]bool{}
		for _, a := range r.Args {
			if !preds[block][a.Type] || seen[a.Type] {
				return fmt.Errorf("invalid phi predecessor %s -> %s", a.Type, block)
			}
			seen[a.Type] = true
		}
		if len(seen) != len(preds[block]) {
			return fmt.Errorf("incomplete phi predecessor set for %s", block)
		}
	}
	return nil
}
