package ir

import (
	"strconv"
	"strings"
)

// The IDs are the same closed target grammar as sirTargetTextSpan in TJ.
// Both compilers construct these canonical shapes directly.
const (
	canonicalComment = 1 + iota
	canonicalLabel
	canonicalAlloca
	canonicalLoad
	canonicalStore
	canonicalGEP
	canonicalBinary
	canonicalSelect
	canonicalCast
	canonicalUnary
	canonicalPhi
	canonicalCall
	canonicalBranch
	canonicalCond
	canonicalRet
	canonicalStringStore
	canonicalStackBox
)

type canonicalTarget struct {
	kind   int
	fields []string
}

func targetArray(n int, t Type) string { return "[" + strconv.Itoa(n) + " x " + string(t) + "]" }
func targetRoot(n int) string          { return "%sir.root." + strconv.Itoa(n) }
func targetPack(id ValueID) string     { return "%sir.pack." + strconv.Itoa(int(id)) }

// Calls and phis retain typed operand pairs for module analysis. Their
// canonical field order is produced at the final tape boundary.
func (r TargetRecord) canonical() canonicalTarget { return r.canonicalInto(nil) }

// Scratch is consumed synchronously by the tape builder; retained records never alias it.
func (r TargetRecord) canonicalInto(scratch []string) canonicalTarget {
	switch r.Kind {
	case TargetLabel:
		return canonicalTarget{canonicalLabel, append(scratch[:0], r.Target)}
	case TargetCall:
		a := append(scratch[:0], r.Result, r.Type, r.Target)
		for _, arg := range r.Args {
			a = append(a, arg.Type, arg.Value)
		}
		return canonicalTarget{canonicalCall, a}
	case TargetPhi:
		a := append(scratch[:0], r.Result, r.Type)
		for _, arg := range r.Args {
			a = append(a, arg.Value, arg.Type)
		}
		return canonicalTarget{canonicalPhi, a}
	default:
		return canonicalTarget{r.Kind, r.Fields}
	}
}

// One closed final rendering grammar for both Go's retained representations.
// Native TJ uses the same kinds and operand ordering.  LLVM text is formed
// only here; branch/phi labels can be remapped without text substitution.
func (r canonicalTarget) render(w *strings.Builder, edges map[string]string) {
	a := r.fields
	put := func(parts ...string) {
		for _, p := range parts {
			w.WriteString(p)
		}
	}
	if r.kind == canonicalLabel {
		put(a[0], ":\n")
		return
	}
	w.WriteString("  ")
	switch r.kind {
	case canonicalComment:
		put(a[0])
	case canonicalAlloca:
		put(a[0], " = alloca ", a[1])
	case canonicalLoad:
		put(a[0], " = load ", a[1], ", ptr ", a[2])
	case canonicalStore:
		put("store ", a[0], " ", a[1], ", ptr ", a[2])
	case canonicalGEP:
		put(a[0], " = getelementptr ", a[1], a[2], ", ptr ", a[3])
		for j := 4; j < len(a); j += 2 {
			put(", ", a[j], " ", a[j+1])
		}
	case canonicalBinary:
		put(a[0], " = ", a[1], " ", a[2], " ", a[3], ", ", a[4])
	case canonicalSelect:
		put(a[0], " = select i1 ", a[1], ", ", a[2], " ", a[3], ", ", a[2], " ", a[4])
	case canonicalCast:
		put(a[0], " = ", a[1], " ", a[2], " ", a[3], " to ", a[4])
	case canonicalUnary:
		put(a[0], " = ", a[1], " ", a[2], " ", a[3])
	case canonicalPhi:
		put(a[0], " = phi ", a[1], " ")
		for j := 2; j < len(a); j += 2 {
			if j > 2 {
				put(", ")
			}
			label := a[j+1]
			if v := edges[label]; v != "" {
				label = v
			}
			put("[ ", a[j], ", %", label, " ]")
		}
	case canonicalCall:
		if a[0] != "" {
			put(a[0], " = ")
		}
		put("call ", a[1], " @", a[2], "(")
		for j := 3; j < len(a); j += 2 {
			if j > 3 {
				put(", ")
			}
			put(a[j], " ", a[j+1])
		}
		put(")")
	case canonicalBranch:
		put("br label %", a[0])
	case canonicalCond:
		put("br i1 ", a[0], ", label %", a[1], ", label %", a[2])
	case canonicalRet:
		put("ret ", a[0], " ", a[1])
	case canonicalStringStore:
		put("store ", a[0], ` c"`)
		const hex = "0123456789ABCDEF"
		for i := 0; i < len(a[1]); i++ {
			c := a[1][i]
			if c < 32 || c >= 127 || c == '\\' || c == '"' {
				w.WriteByte('\\')
				w.WriteByte(hex[c>>4])
				w.WriteByte(hex[c&15])
			} else {
				w.WriteByte(c)
			}
		}
		put(`\00", ptr `, a[2])
	case canonicalStackBox:
		put(a[0], " = alloca [64 x i8], align 16")
	default:
		panic("invalid canonical target instruction")
	}
	w.WriteByte('\n')
}
