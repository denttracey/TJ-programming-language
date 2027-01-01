package tj

import (
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"fmt"
	"math"
	"os"
	"os/exec"
	"path/filepath"
	"runtime"
	"strings"

	"tjlang/internal/tj/ir"
	"tjlang/internal/tj/knob"
)

// LLVM emits textual LLVM IR. TJ values use an opaque pointer ABI; operations
// are lowered to typed runtime intrinsics, while control flow and calls are LLVM.
type llvmGen struct {
	b            strings.Builder
	globals      strings.Builder
	literalIDs   map[string]int
	n            int
	scopes       []map[string]string
	loops        []loopIR
	catches      []string
	funcs        map[string]FnDecl
	structs      map[string]StructDecl
	classes      map[string]ClassDecl
	types        []map[string]string
	currentClass string
	ret          string
	terminated   bool
	typedEnabled bool
}
type loopIR struct{ brk, cont string }

func (g *llvmGen) tmp() string    { g.n++; return fmt.Sprintf("%%v%d", g.n) }
func (g *llvmGen) label(s string) { fmt.Fprintf(&g.b, "%s:\n", s); g.terminated = false }
func (g *llvmGen) emit(s string) {
	if !g.terminated {
		g.b.WriteString("  " + s + "\n")
		if len(g.catches) > 0 && nativeCallMayThrow(s) {
			check := g.tmp()
			id := g.n + 1
			g.emit(fmt.Sprintf("%s = call i1 @tj_has_error()", check))
			g.emit(fmt.Sprintf("br i1 %s, label %%%s, label %%error.ok.%d", check, g.catches[len(g.catches)-1], id))
			g.terminated = true
			g.label(fmt.Sprintf("error.ok.%d", id))
		}
	}
}
func (g *llvmGen) branch(s string) { g.emit("br label %" + s); g.terminated = true }
func (g *llvmGen) push() {
	g.scopes = append(g.scopes, map[string]string{})
	g.types = append(g.types, map[string]string{})
}
func (g *llvmGen) pop() { g.scopes = g.scopes[:len(g.scopes)-1]; g.types = g.types[:len(g.types)-1] }
func (g *llvmGen) declareType(n, t string) {
	g.types[len(g.types)-1][n] = t
}
func (g *llvmGen) findType(n string) string {
	for i := len(g.types) - 1; i >= 0; i-- {
		if t, ok := g.types[i][n]; ok {
			return t
		}
	}
	return ""
}
func (g *llvmGen) classCallReceiver(e Expr) (string, Expr) {
	if superReceiver(e) {
		if cl, ok := g.classes[g.currentClass]; ok {
			return cl.Parent, Name{base{e.At()}, "self", new(int)}
		}
		return "", nil
	}
	if n, ok := e.(Name); ok {
		if _, local := g.findName(n); !local {
			if _, ok := g.classes[n.S]; ok {
				return n.S, nil
			}
		}
	}
	return g.inferValueType(e), e
}
func (g *llvmGen) method(class, name string) (string, ClassMethod, bool) {
	seen := map[string]bool{}
	for class != "" && !seen[class] {
		seen[class] = true
		c, ok := g.classes[class]
		if !ok {
			return "", ClassMethod{}, false
		}
		for _, m := range c.Methods {
			if m.Fn.Name == name {
				return class, m, true
			}
		}
		class = c.Parent
	}
	return "", ClassMethod{}, false
}
func (g *llvmGen) classFields(class string) []ClassField {
	seen := map[string]bool{}
	var out []ClassField
	var walk func(string)
	walk = func(n string) {
		if n == "" || seen[n] {
			return
		}
		seen[n] = true
		c := g.classes[n]
		walk(c.Parent)
		for _, f := range c.Fields {
			out = append(out, f)
		}
	}
	walk(class)
	return out
}
func (g *llvmGen) find(n string) (string, bool) {
	for i := len(g.scopes) - 1; i >= 0; i-- {
		if v, ok := g.scopes[i][n]; ok {
			return v, true
		}
	}
	return "", false
}
func (g *llvmGen) declare(n string, v string) { g.scopes[len(g.scopes)-1][n] = v }

// Keep names for diagnostics and unannotated synthetic nodes. Checked local
// references prefer the checker-issued identity, not the identifier spelling.
func (g *llvmGen) declareSymbol(name, slot string, ref *int) {
	g.declare(name, slot)
	if key := symbolKey(ref); key != "" {
		g.declare(key, slot)
	}
}
func (g *llvmGen) declareSymbolType(name, typ string, ref *int) {
	g.declareType(name, typ)
	if key := symbolKey(ref); key != "" {
		g.declareType(key, typ)
	}
}
func (g *llvmGen) findName(n Name) (string, bool) {
	if key := symbolKey(n.Binding); key != "" {
		if v, ok := g.find(key); ok {
			return v, true
		}
	}
	return g.find(n.S)
}
func (g *llvmGen) findNameType(n Name) string {
	if key := symbolKey(n.Binding); key != "" {
		if _, ok := g.find(key); ok {
			return g.findType(key)
		}
	}
	return g.findType(n.S)
}
func llvmStr(s string) string {
	var b strings.Builder
	b.WriteString("c\"")
	for _, c := range []byte(s) {
		if c == 0 || c == '\\' || c == '"' || c < 32 || c >= 127 {
			fmt.Fprintf(&b, "\\%02X", c)
		} else {
			b.WriteByte(c)
		}
	}
	b.WriteString("\\00\"")
	return b.String()
}
func (g *llvmGen) cstr(s string) string {
	if len(s) <= 128 {
		if id := g.literalIDs[s]; id > 0 {
			return fmt.Sprintf("@.s%d", id)
		}
	}
	g.n++
	name := fmt.Sprintf("@.s%d", g.n)
	if len(s) <= 128 {
		if g.literalIDs == nil {
			g.literalIDs = make(map[string]int)
		}
		g.literalIDs[s] = g.n
	}
	fmt.Fprintf(&g.globals, "%s = private unnamed_addr constant [%d x i8] %s\n", name, len([]byte(s))+1, llvmStr(s))
	return name
}
func (g *llvmGen) call(fn string, args ...string) string {
	v := g.tmp()
	g.emit(fmt.Sprintf("%s = call ptr @%s(%s)", v, fn, strings.Join(args, ", ")))
	return v
}

// packPointers lowers a list of opaque pointers to a contiguous pointer array.
// The runtime consumes this fixed-ABI representation instead of C varargs,
// whose calling convention differs across targets (notably Apple Silicon).
func (g *llvmGen) packPointers(values []string) string {
	n := len(values)
	allocN := n
	if allocN == 0 {
		allocN = 1
	}
	arr := g.tmp()
	g.emit(fmt.Sprintf("%s = alloca [%d x ptr]", arr, allocN))
	for i, value := range values {
		ptr := g.tmp()
		g.emit(fmt.Sprintf("%s = getelementptr inbounds [%d x ptr], ptr %s, i32 0, i32 %d", ptr, allocN, arr, i))
		g.emit(fmt.Sprintf("store ptr %s, ptr %s", value, ptr))
	}
	first := g.tmp()
	g.emit(fmt.Sprintf("%s = getelementptr inbounds [%d x ptr], ptr %s, i32 0, i32 0", first, allocN, arr))
	return first
}

// foldPrimitive evaluates side-effect-free primitive expressions before LLVM emission.
// This removes boxed runtime calls for constant arithmetic, comparisons and boolean logic.
func foldPrimitive(e Expr) (any, bool) {
	switch x := e.(type) {
	case Lit:
		return x.V, true
	case Unary:
		v, ok := foldPrimitive(x.X)
		if !ok {
			return nil, false
		}
		switch a := v.(type) {
		case int64:
			if x.Op == "~" {
				return ^a, true
			}
			if x.Op == "-" {
				return -a, true
			}
			if x.Op == "+" {
				return a, true
			}
		case float64:
			if x.Op == "-" {
				return -a, true
			}
			if x.Op == "+" {
				return a, true
			}
		case bool:
			if x.Op == "!" {
				return !a, true
			}
		}
	case Binary:
		a, oka := foldPrimitive(x.L)
		b, okb := foldPrimitive(x.R)
		if !oka || !okb {
			return nil, false
		}
		if ai, ok := a.(int64); ok {
			if bi, yes := b.(int64); yes {
				switch x.Op {
				case "&":
					return ai & bi, true
				case "|":
					return ai | bi, true
				case "^":
					return ai ^ bi, true
				case "<<":
					if bi >= 0 && bi < 64 {
						return ai << uint(bi), true
					}
				case ">>":
					if bi >= 0 && bi < 64 {
						return ai >> uint(bi), true
					}
				case "+":
					return ai + bi, true
				case "-":
					return ai - bi, true
				case "*":
					return ai * bi, true
				case "/":
					if bi != 0 {
						return ai / bi, true
					}
				case "%":
					if bi != 0 {
						return ai % bi, true
					}
				case "==":
					return ai == bi, true
				case "!=":
					return ai != bi, true
				case "<":
					return ai < bi, true
				case "<=":
					return ai <= bi, true
				case ">":
					return ai > bi, true
				case ">=":
					return ai >= bi, true
				}
			}
		}
		if af, ok := a.(float64); ok {
			if bf, yes := b.(float64); yes {
				switch x.Op {
				case "+":
					return af + bf, true
				case "-":
					return af - bf, true
				case "*":
					return af * bf, true
				case "/":
					if bf != 0 {
						return af / bf, true
					}
				case "==":
					return af == bf, true
				case "!=":
					return af != bf, true
				case "<":
					return af < bf, true
				case "<=":
					return af <= bf, true
				case ">":
					return af > bf, true
				case ">=":
					return af >= bf, true
				}
			}
		}
		if ab, ok := a.(bool); ok {
			if bb, yes := b.(bool); yes {
				switch x.Op {
				case "&&":
					return ab && bb, true
				case "||":
					return ab || bb, true
				case "==":
					return ab == bb, true
				case "!=":
					return ab != bb, true
				}
			}
		}
	}
	return nil, false
}

// nativeType maps source primitive types to their unboxed LLVM representation.
func nativeType(t string) string {
	switch t {
	case "int", "int64":
		return "i64"
	case "float", "float64":
		return "double"
	case "bool":
		return "i1"
	}
	return ""
}

// inferNativeExprType determines whether an expression can stay in an unboxed
// primitive representation without emitting IR. Aggregate and dynamic values
// intentionally remain opaque pointers.
func (g *llvmGen) inferNativeExprType(e Expr) string {
	if !g.typedEnabled {
		return ""
	}
	switch x := e.(type) {
	case Lit:
		switch x.V.(type) {
		case int64:
			return "i64"
		case float64:
			return "double"
		case bool:
			return "i1"
		}
	case Name:
		return nativeType(g.findNameType(x))
	case Unary:
		if x.Op == numericMapKeyCast {
			return "double"
		}
		t := g.inferNativeExprType(x.X)
		if x.Op == "!" && t == "i1" {
			return "i1"
		}
		if x.Op == "~" && t == "i64" {
			return t
		}
		if (x.Op == "+" || x.Op == "-") && (t == "i64" || t == "double") {
			return t
		}
	case Binary:
		a, b := g.inferNativeExprType(x.L), g.inferNativeExprType(x.R)
		if a == "" || a != b {
			return ""
		}
		switch x.Op {
		case "==", "!=", "<", "<=", ">", ">=":
			return "i1"
		case "&&", "||":
			if a == "i1" {
				return "i1"
			}
		case "+", "-", "*", "/":
			if a == "i64" || a == "double" {
				return a
			}
		case "%", "&", "|", "^", "<<", ">>":
			if a == "i64" {
				return a
			}
		}
	case Call:
		if n, ok := x.F.(Name); ok {
			if n.S == "mapInt" {
				return "i64"
			}
			if f, yes := g.funcs[n.S]; yes {
				return nativeType(f.Ret)
			}
		}
		if f, ok := x.F.(Field); ok {
			if class, _ := g.classCallReceiver(f.X); class != "" {
				if _, yes := g.classes[class]; yes {
					if _, m, found := g.method(class, f.N); found {
						return nativeType(m.Fn.Ret)
					}
				}
			}
		}
	}
	return ""
}

// inferValueType carries source-level reference/aggregate types through locals.
// Aggregate slots are still opaque pointers; the type lets field/index reads use
// primitive-returning runtime accessors when their element type is statically known.
func (g *llvmGen) inferValueType(e Expr) string {
	switch x := e.(type) {
	case Lit:
		switch x.V.(type) {
		case int64:
			return "int"
		case float64:
			return "float64"
		case bool:
			return "bool"
		case string:
			return "string"
		}
	case Name:
		return g.findNameType(x)
	case StructLit:
		return x.Type
	case Array:
		if x.Type != "" {
			return x.Type
		}
		if len(x.Items) == 0 {
			return "[]any"
		}
		t := g.inferValueType(x.Items[0])
		if t == "" {
			return "[]any"
		}
		for _, item := range x.Items[1:] {
			if g.inferValueType(item) != t {
				return "[]any"
			}
		}
		return "[]" + t
	case MapLit:
		if len(x.Keys) == 0 {
			return "map[any]any"
		}
		kt, vt := g.inferValueType(x.Keys[0]), g.inferValueType(x.Vals[0])
		if kt == "" || vt == "" {
			return "map[any]any"
		}
		for i := 1; i < len(x.Keys); i++ {
			if g.inferValueType(x.Keys[i]) != kt || g.inferValueType(x.Vals[i]) != vt {
				return "map[" + kt + "]any"
			}
		}
		return "map[" + kt + "]" + vt
	case Call:
		if n, ok := x.F.(Name); ok {
			if f, exists := g.funcs[n.S]; exists && collectionCallName(n.S) {
				return f.Ret
			}
			// Built-in string-producing functions are not user declarations, but
			// their result types must survive in locals so instance methods lower
			// to the string runtime instead of a user-function call.
			if n.S == "asType" && len(x.Args) == 2 {
				if typ, ok := concreteTypeLiteral(x.Args[1]); ok {
					return typ
				}
			}
			if n.S == "iterationSequence" && len(x.Args) == 1 {
				t := g.inferValueType(x.Args[0])
				if t == "string" {
					return "[]string"
				}
				if i := strings.Index(t, "]"); strings.HasPrefix(t, "map[") && i >= 0 {
					return "[]" + t[4:i]
				}
				return t
			}
			if (n.S == "pop" || n.S == "removeAt") && len(x.Args) > 0 {
				return strings.TrimPrefix(g.inferValueType(x.Args[0]), "[]")
			}
			if n.S == "mapKeys" && len(x.Args) == 1 {
				t := g.inferValueType(x.Args[0])
				if i := strings.Index(t, "]"); strings.HasPrefix(t, "map[") && i >= 0 {
					return "[]" + t[4:i]
				}
			}
			if n.S == "mapGet" && len(x.Args) == 3 {
				t := g.inferValueType(x.Args[0])
				if i := strings.Index(t, "]"); strings.HasPrefix(t, "map[") && i >= 0 {
					return t[i+1:]
				}
			}
			if spec, ok := fixedBuiltins[n.S]; ok {
				return spec.ret
			}
			switch n.S {
			case "bytearray", "asBytearray":
				return "bytearray"
			case "bytes", "asBytes", "bytesFromHex", "bytesEncode", "bytesSlice", "readBytes", "tcpRecvBytes", "readFileBytesAt":
				return "bytes"
			case "bytesHex", "bytesDecode", "sha1Bytes":
				return "string"
			case "spawn", "join", "netJobStart", "hexByteAt", "httpSeedBatch", "httpSeedBatchStart", "httpSeedBatchPoll", "httpSeedBatchCancel", "tcpConnectStart", "tcpConnectStatus", "tcpSendSomeBytes", "tcpRecvInto":
				return "int"
			case "writeBytes", "taskYield":
				return "bool"
			case "netJobPoll", "input", "substr", "charAt", "toString", "intToString":
				return "string"
			}
			if f, yes := g.funcs[n.S]; yes {
				return f.Ret
			}
			if _, yes := g.classes[n.S]; yes {
				return n.S
			}
		}
		if f, ok := x.F.(Field); ok {
			if b, yes := f.X.(Name); yes && b.S == "bytes" && f.N == "fromhex" {
				return "bytes"
			}
			if t := g.inferValueType(f.X); strings.HasPrefix(t, "[]") && (f.N == "pop" || f.N == "removeAt") {
				return t[2:]
			}
			if m, ok := lookupBinaryMethod(g.inferValueType(f.X), f.N); ok {
				return m.ret
			}
			if class, _ := g.classCallReceiver(f.X); class != "" {
				if _, m, found := g.method(class, f.N); found {
					return m.Fn.Ret
				}
			}
		}
	case Field:
		recvType := g.inferValueType(x.X)
		if st, ok := g.structs[recvType]; ok {
			for _, f := range st.Fields {
				if f.Name == x.N {
					return f.Type
				}
			}
		}
		if cl, ok := g.classes[recvType]; ok {
			for _, f := range g.classFields(cl.Name) {
				if f.Name == x.N {
					return f.Type
				}
			}
		}
	case Index:
		t := g.inferValueType(x.X)
		if t == "bytes" || t == "bytearray" {
			return "int"
		}
		if t == "string" {
			return "string"
		}
		if strings.HasPrefix(t, "[]") {
			return strings.TrimPrefix(t, "[]")
		}
		if strings.HasPrefix(t, "map[") {
			if end := strings.Index(t, "]"); end >= 0 && end+1 < len(t) {
				return t[end+1:]
			}
		}
	case Unary:
		if x.Op == numericMapKeyCast {
			return "float64"
		}
		t := g.inferValueType(x.X)
		if x.Op == "!" {
			return "bool"
		}
		return t
	case Binary:
		a, b := g.inferValueType(x.L), g.inferValueType(x.R)
		switch x.Op {
		case "==", "!=", "<", "<=", ">", ">=", "&&", "||":
			return "bool"
		}
		if a == b {
			return a
		}
		if (a == "int" || a == "float64") && (b == "int" || b == "float64") {
			return "float64"
		}
	}
	return ""
}

func llvmFloatLiteral(v float64) string { return fmt.Sprintf("0x%016X", math.Float64bits(v)) }

func nativeAccessorSuffix(typ string) string {
	switch nativeType(typ) {
	case "i64":
		return "int"
	case "double":
		return "float"
	case "i1":
		return "bool"
	}
	return ""
}

func (g *llvmGen) inferFieldType(receiver Expr, field string) string {
	t := g.inferValueType(receiver)
	if st, ok := g.structs[t]; ok {
		for _, f := range st.Fields {
			if f.Name == field {
				return f.Type
			}
		}
	}
	if cl, ok := g.classes[t]; ok {
		for _, f := range g.classFields(cl.Name) {
			if f.Name == field {
				return f.Type
			}
		}
	}
	return ""
}

// nativeExpr emits a typed SSA value for the deliberately small, side-effect-free
// primitive subset. Values are boxed only when they cross a dynamic/runtime boundary.
func (g *llvmGen) nativeExpr(e Expr) (string, string, bool, error) {
	if u, ok := e.(Unary); ok && u.Op == numericMapKeyCast {
		if lit, ok := foldPrimitive(u.X); ok {
			if i, ok := lit.(int64); ok {
				return llvmFloatLiteral(float64(i)), "double", true, nil
			}
		}
		boxed, err := g.expr(u.X)
		if err != nil {
			return "", "", false, err
		}
		v, _ := g.widenNative(g.unboxNative(boxed, "i64"), "i64", "double")
		return v, "double", true, nil
	}
	if !g.typedEnabled {
		return "", "", false, nil
	}
	if c, ok := e.(Call); ok && len(g.catches) == 0 {
		if n, ok := c.F.(Name); ok && n.S == "mapInt" && len(c.Args) == 2 {
			a, err := g.expr(c.Args[0])
			if err != nil {
				return "", "", false, err
			}
			b, err := g.expr(c.Args[1])
			if err != nil {
				return "", "", false, err
			}
			v := g.tmp()
			g.emit(fmt.Sprintf("%s = call i64 @tj_map_int_i64(ptr %s, ptr %s)", v, a, b))
			return v, "i64", true, nil
		}
		if n, ok := c.F.(Name); ok && ((n.S == "compilerPackedGet" && len(c.Args) == 2) || (n.S == "compilerPackedLen" && len(c.Args) == 1)) {
			buffer, err := g.expr(c.Args[0])
			if err != nil {
				return "", "", false, err
			}
			args := []string{"ptr " + buffer}
			name := "tj_compiler_packed_len_i64"
			if n.S == "compilerPackedGet" {
				name = "tj_compiler_packed_get_i64"
				index, typ, ok, er := g.nativeExpr(c.Args[1])
				if er != nil {
					return "", "", false, er
				}
				if ok && typ == "i64" {
					name = "tj_compiler_packed_get_raw_i64"
					args = append(args, "i64 "+index)
				} else if ok {
					args = append(args, "ptr "+g.boxNative(index, typ))
				} else {
					index, er = g.expr(c.Args[1])
					if er != nil {
						return "", "", false, er
					}
					args = append(args, "ptr "+index)
				}
			}
			v := g.tmp()
			g.emit(fmt.Sprintf("%s = call i64 @%s(%s)", v, name, strings.Join(args, ", ")))
			return v, "i64", true, nil
		}
	}
	switch x := e.(type) {
	case Lit:
		switch v := x.V.(type) {
		case int64:
			return fmt.Sprintf("%d", v), "i64", true, nil
		case float64:
			return llvmFloatLiteral(v), "double", true, nil
		case bool:
			if v {
				return "1", "i1", true, nil
			}
			return "0", "i1", true, nil
		}
	case Name:
		if slot, ok := g.findName(x); ok {
			ty := nativeType(g.findNameType(x))
			if ty != "" {
				v := g.tmp()
				g.emit(fmt.Sprintf("%s = load %s, ptr %s", v, ty, slot))
				return v, ty, true, nil
			}
		}
	case Unary:
		a, t, ok, err := g.nativeExpr(x.X)
		if err != nil || !ok {
			return "", "", false, err
		}
		switch x.Op {
		case "+":
			return a, t, true, nil
		case "-":
			v := g.tmp()
			if t == "double" {
				g.emit(fmt.Sprintf("%s = fneg double %s", v, a))
			} else if t == "i64" {
				g.emit(fmt.Sprintf("%s = sub i64 0, %s", v, a))
			} else {
				return "", "", false, nil
			}
			return v, t, true, nil
		case "~":
			if t != "i64" {
				return "", "", false, nil
			}
			v := g.tmp()
			g.emit(fmt.Sprintf("%s = xor i64 %s, -1", v, a))
			return v, t, true, nil
		case "!":
			if t != "i1" {
				return "", "", false, nil
			}
			v := g.tmp()
			g.emit(fmt.Sprintf("%s = xor i1 %s, true", v, a))
			return v, "i1", true, nil
		}
	case Binary:
		if x.Op == "&&" || x.Op == "||" {
			return "", "", false, nil
		}
		// The boxed mixed-type path must be chosen before evaluating either
		// operand; retrying after a call would execute user effects twice.
		left, right := nativeType(g.inferValueType(x.L)), nativeType(g.inferValueType(x.R))
		if left != "" && right != "" && left != right {
			return "", "", false, nil
		}
		a, at, aok, err := g.nativeExpr(x.L)
		if err != nil || !aok {
			return "", "", false, err
		}
		b, bt, bok, err := g.nativeExpr(x.R)
		if err != nil || !bok {
			return "", "", false, err
		}
		if at != bt {
			return "", "", false, nil
		}
		op := ""
		result := at
		switch x.Op {
		case "+":
			if at == "double" {
				op = "fadd"
			} else if at == "i64" {
				op = "add"
			}
		case "-":
			if at == "double" {
				op = "fsub"
			} else if at == "i64" {
				op = "sub"
			}
		case "*":
			if at == "double" {
				op = "fmul"
			} else if at == "i64" {
				op = "mul"
			}
		case "/":
			if at == "double" {
				op = "fdiv"
			} else if at == "i64" {
				op = "sdiv"
			}
		case "&", "|", "^", "<<", ">>":
			if at == "i64" {
				op = map[string]string{"&": "and", "|": "or", "^": "xor", "<<": "shl", ">>": "ashr"}[x.Op]
				if x.Op == "<<" || x.Op == ">>" {
					b = g.legacyShiftCount(b, validLiteralShift(x.R))
				}
			}
		case "%":
			if at == "i64" {
				op = "srem"
			}
		case "==", "!=", "<", "<=", ">", ">=":
			result = "i1"
			if at == "double" {
				switch x.Op {
				case "==":
					op = "oeq"
				case "!=":
					op = "une"
				case "<":
					op = "olt"
				case "<=":
					op = "ole"
				case ">":
					op = "ogt"
				case ">=":
					op = "oge"
				}
			} else {
				switch x.Op {
				case "==":
					op = "eq"
				case "!=":
					op = "ne"
				case "<":
					op = "slt"
				case "<=":
					op = "sle"
				case ">":
					op = "sgt"
				case ">=":
					op = "sge"
				}
			}
		case "&&":
			if at == "i1" {
				op = "and"
			}
		case "||":
			if at == "i1" {
				op = "or"
			}
		}
		if op == "" {
			return "", "", false, nil
		}
		v := g.tmp()
		if at == "double" && result == "i1" {
			g.emit(fmt.Sprintf("%s = fcmp %s double %s, %s", v, op, a, b))
		} else if result == "i1" {
			if at == "i1" {
				switch op {
				case "slt", "sle", "sgt", "sge":
					op = "u" + op[1:]
				}
			}
			g.emit(fmt.Sprintf("%s = icmp %s %s %s, %s", v, op, at, a, b))
		} else if at == "i64" && (op == "sdiv" || op == "srem") {
			helper := map[string]string{"sdiv": "div", "srem": "rem"}[op]
			g.emit(fmt.Sprintf("%s = call i64 @tj_int_%s(i64 %s, i64 %s)", v, helper, a, b))
		} else {
			g.emit(fmt.Sprintf("%s = %s %s %s, %s", v, op, at, a, b))
		}
		return v, result, true, nil
	case Field:
		fieldType := g.inferFieldType(x.X, x.N)
		suffix := nativeAccessorSuffix(fieldType)
		if suffix != "" {
			obj, er := g.expr(x.X)
			if er != nil {
				return "", "", false, er
			}
			name := g.cstr(x.N)
			resultType := nativeType(fieldType)
			result := g.tmp()
			g.emit(fmt.Sprintf("%s = call %s @tj_field_%s(ptr %s, ptr %s)", result, resultType, suffix, obj, name))
			return result, resultType, true, nil
		}
	case Index:
		if len(g.catches) > 0 {
			return "", "", false, nil
		}
		valueType := g.inferValueType(x)
		suffix := nativeAccessorSuffix(valueType)
		if suffix != "" {
			obj, er := g.expr(x.X)
			if er != nil {
				return "", "", false, er
			}
			idx, er := g.expr(checkedIndexKey(x))
			if er != nil {
				return "", "", false, er
			}
			resultType := nativeType(valueType)
			result := g.tmp()
			g.emit(fmt.Sprintf("%s = call %s @tj_index_%s(ptr %s, ptr %s)", result, resultType, suffix, obj, idx))
			return result, resultType, true, nil
		}
	case Call:
		var fnName string
		var params []Param
		var retType string
		var args []string
		isMethod := false
		if n, ok := x.F.(Name); ok {
			if f, yes := g.funcs[n.S]; yes {
				fnName, params, retType = "tj_fn_"+n.S, f.Params, f.Ret
			}
		} else if f, ok := x.F.(Field); ok {
			if class, recv := g.classCallReceiver(f.X); class != "" {
				if _, yes := g.classes[class]; yes {
					if owner, m, found := g.method(class, f.N); found {
						fnName, params, retType = "tj_method_"+owner+"_"+f.N, m.Fn.Params, m.Fn.Ret
						if !m.Static && !superReceiver(f.X) {
							if symbol := virtualMethodSymbol(g.classes, owner, f.N); symbol != "" {
								fnName = "tj_method_" + symbol
							}
						}
						if nativeType(retType) == "" {
							return "", "", false, nil
						}
						isMethod = !m.Static
						if isMethod {
							obj, er := g.expr(recv)
							if er != nil {
								return "", "", false, er
							}
							args = append(args, "ptr "+obj)
						}
					}
				}
			}
		}
		if fnName != "" && nativeType(retType) != "" {
			for i, a := range x.Args {
				paramIndex := i
				if isMethod {
					paramIndex++
				}
				if paramIndex < len(params) {
					expected := nativeType(params[paramIndex].Type)
					if expected != "" {
						v, vt, ok, er := g.nativeExpr(a)
						if er != nil {
							return "", "", false, er
						}
						if ok {
							v, ok = g.widenNative(v, vt, expected)
						}
						if !ok {
							boxed, er := g.expr(a)
							if er != nil {
								return "", "", false, er
							}
							v = g.unboxNative(boxed, expected)
						}
						args = append(args, expected+" "+v)
					} else {
						v, er := g.expr(a)
						if er != nil {
							return "", "", false, er
						}
						args = append(args, "ptr "+v)
					}
				} else {
					v, er := g.expr(a)
					if er != nil {
						return "", "", false, er
					}
					args = append(args, "ptr "+v)
				}
			}
			resultType := nativeType(retType)
			result := g.tmp()
			g.emit(fmt.Sprintf("%s = call %s @%s(%s)", result, resultType, fnName, strings.Join(args, ", ")))
			return result, resultType, true, nil
		}
	}
	return "", "", false, nil
}

// Widen the already evaluated signed integer directly in LLVM. Do not call
// expr(e) again: an integer expression may have observable side effects.
func (g *llvmGen) widenNative(v, from, to string) (string, bool) {
	if from == to {
		return v, true
	}
	if from == "i64" && to == "double" {
		r := g.tmp()
		g.emit(fmt.Sprintf("%s = sitofp i64 %s to double", r, v))
		return r, true
	}
	return v, false
}

func (g *llvmGen) unboxNative(v, t string) string {
	r := g.tmp()
	switch t {
	case "i64":
		g.emit(fmt.Sprintf("%s = call i64 @tj_unbox_int(ptr %s)", r, v))
	case "double":
		g.emit(fmt.Sprintf("%s = call double @tj_unbox_float(ptr %s)", r, v))
	case "i1":
		g.emit(fmt.Sprintf("%s = call i1 @tj_unbox_bool(ptr %s)", r, v))
	}
	return r
}

func (g *llvmGen) boxNative(v, t string) string {
	switch t {
	case "i64":
		return g.call("tj_int", "i64 "+v)
	case "double":
		return g.call("tj_float", "double "+v)
	case "i1":
		z := g.tmp()
		g.emit(fmt.Sprintf("%s = zext i1 %s to i32", z, v))
		return g.call("tj_bool", "i32 "+z)
	}
	return v
}

// Fast path only for side-effect-free integer comparisons and Boolean locals.
// Other conditions use the existing boxed path, preserving evaluation semantics.
func (g *llvmGen) condition(e Expr) (string, error) {
	simple := func(e Expr) bool {
		switch e.(type) {
		case Lit, Name:
			return true
		}
		return false
	}
	direct := simple(e) && g.inferNativeExprType(e) == "i1"
	if b, ok := e.(Binary); ok && simple(b.L) && simple(b.R) && g.inferNativeExprType(b.L) == "i64" && g.inferNativeExprType(b.R) == "i64" {
		switch b.Op {
		case "==", "!=", "<", "<=", ">", ">=":
			direct = true
		}
	}
	if direct {
		v, t, ok, err := g.nativeExpr(e)
		if err != nil {
			return "", err
		}
		if ok && t == "i1" {
			return v, nil
		}
	}
	c, err := g.expr(e)
	if err != nil {
		return "", err
	}
	t := g.tmp()
	g.emit(t + " = call i1 @tj_truth(ptr " + c + ")")
	return t, nil
}

func (g *llvmGen) expr(e Expr) (string, error) {
	if v, t, ok, err := g.nativeExpr(e); err != nil {
		return "", err
	} else if ok {
		return g.boxNative(v, t), nil
	}
	switch e.(type) {
	case Unary, Binary:
		if v, ok := foldPrimitive(e); ok {
			return g.expr(Lit{V: v})
		}
	}
	switch x := e.(type) {
	case Lit:
		switch v := x.V.(type) {
		case int64:
			return g.call("tj_int", fmt.Sprintf("i64 %d", v)), nil
		case float64:
			return g.call("tj_float", fmt.Sprintf("double %s", llvmFloatLiteral(v))), nil
		case bool:
			i := 0
			if v {
				i = 1
			}
			return g.call("tj_bool", fmt.Sprintf("i32 %d", i)), nil
		case string:
			s := g.cstr(v)
			if strings.ContainsRune(v, 0) {
				return g.call("tj_string_n", fmt.Sprintf("ptr %s", s), fmt.Sprintf("i64 %d", len(v))), nil
			}
			return g.call("tj_string", fmt.Sprintf("ptr %s", s)), nil
		}
	case Name:
		if v, ok := g.findName(x); ok {
			r := g.tmp()
			g.emit(r + " = load ptr, ptr " + v)
			return r, nil
		}
		return "", diag(x.At(), "undefined variable '%s'", x.S)
	case Unary:
		a, e := g.expr(x.X)
		if e != nil {
			return "", e
		}
		s := g.cstr(x.Op)
		return g.call("tj_unary", "ptr "+s, "ptr "+a), nil
	case Binary:
		if x.Op == "&&" || x.Op == "||" {
			a, e := g.expr(x.L)
			if e != nil {
				return "", e
			}
			truth := g.tmp()
			g.emit(truth + " = call i1 @tj_truth(ptr " + a + ")")
			rhs, end := fmt.Sprintf("logic.rhs.%d", g.n+1), fmt.Sprintf("logic.end.%d", g.n+1)
			out := g.tmp()
			g.emit(out + " = alloca ptr")
			def := 0
			if x.Op == "||" {
				def = 1
			}
			dv := g.call("tj_bool", fmt.Sprintf("i32 %d", def))
			g.emit("store ptr " + dv + ", ptr " + out)
			if x.Op == "&&" {
				g.emit("br i1 " + truth + ", label %" + rhs + ", label %" + end)
			} else {
				g.emit("br i1 " + truth + ", label %" + end + ", label %" + rhs)
			}
			g.terminated = true
			g.label(rhs)
			b, e := g.expr(x.R)
			if e != nil {
				return "", e
			}
			g.emit("store ptr " + b + ", ptr " + out)
			g.branch(end)
			g.label(end)
			r := g.tmp()
			g.emit(r + " = load ptr, ptr " + out)
			return r, nil
		}
		a, e := g.expr(x.L)
		if e != nil {
			return "", e
		}
		b, e := g.expr(x.R)
		if e != nil {
			return "", e
		}
		s := g.cstr(x.Op)
		return g.call("tj_binary", "ptr "+s, "ptr "+a, "ptr "+b), nil
	case Call:
		if f, ok := x.F.(Field); ok {
			if b, yes := f.X.(Name); yes && b.S == "bytes" && f.N == "fromhex" {
				v, e := g.expr(x.Args[0])
				if e != nil {
					return "", e
				}
				return g.call("tj_bytes_fromhex", "ptr "+v), nil
			}
			if t := g.inferValueType(f.X); strings.HasPrefix(t, "[]") && (f.N == "pop" || f.N == "removeAt") {
				args := []string{}
				for _, a := range append([]Expr{f.X}, x.Args...) {
					v, e := g.expr(a)
					if e != nil {
						return "", e
					}
					args = append(args, "ptr "+v)
				}
				return g.call(fixedBuiltins[f.N].native, args...), nil
			}
			if m, ok := lookupBinaryMethod(g.inferValueType(f.X), f.N); ok {
				r, e := g.expr(f.X)
				if e != nil {
					return "", e
				}
				args := []string{"ptr " + r}
				for _, a := range x.Args {
					v, e := g.expr(a)
					if e != nil {
						return "", e
					}
					args = append(args, "ptr "+v)
				}
				return g.call(m.symbol, args...), nil
			}
			if class, recv := g.classCallReceiver(f.X); class != "" {
				if _, yes := g.classes[class]; yes {
					owner, m, found := g.method(class, f.N)
					if !found {
						return "", diag(x.At(), "class %s has no method %s", class, f.N)
					}
					if m.Visibility == "private" && g.currentClass != owner {
						return "", diag(x.At(), "method %s.%s is private", owner, f.N)
					}
					args := []string{}
					offset := 0
					if !m.Static {
						obj, e := g.expr(recv)
						if e != nil {
							return "", e
						}
						args = append(args, "ptr "+obj)
						offset = 1
					}
					for i, a := range x.Args {
						v, er := g.expr(a)
						if er != nil {
							return "", er
						}
						if i+offset < len(m.Fn.Params) {
							if nt := nativeType(m.Fn.Params[i+offset].Type); g.typedEnabled && nt != "" {
								args = append(args, nt+" "+g.unboxNative(v, nt))
								continue
							}
						}
						args = append(args, "ptr "+v)
					}
					symbol := owner + "_" + f.N
					if !m.Static && !superReceiver(f.X) {
						if virtual := virtualMethodSymbol(g.classes, owner, f.N); virtual != "" {
							symbol = virtual
						}
					}
					return g.call("tj_method_"+symbol, args...), nil
				}
			}
		}
		if nm, ok := x.F.(Name); ok {
			if _, isClass := g.classes[nm.S]; isClass {
				fields := g.classFields(nm.S)
				vals := []string{}
				names := []string{}
				for _, f := range fields {
					names = append(names, f.Name)
				}
				sortStrings(names)
				packed := []string{}
				for _, name := range names {
					k := g.cstr(name)
					v := g.call("tj_null")
					packed = append(packed, k, v)
				}
				typ := g.cstr(nm.S)
				obj := g.call("tj_struct_fixed", "ptr "+typ, fmt.Sprintf("i32 %d", len(names)), "ptr "+g.packPointers(packed))
				if owner, _, ok := g.method(nm.S, "init"); ok {
					args := []string{"ptr " + obj}
					_, initMethod, _ := g.method(nm.S, "init")
					for i, a := range x.Args {
						v, e := g.expr(a)
						if e != nil {
							return "", e
						}
						if i+1 < len(initMethod.Fn.Params) {
							if nt := nativeType(initMethod.Fn.Params[i+1].Type); g.typedEnabled && nt != "" {
								args = append(args, nt+" "+g.unboxNative(v, nt))
								continue
							}
						}
						args = append(args, "ptr "+v)
					}
					g.call("tj_method_"+owner+"_init", args...)
				} else if len(x.Args) > 0 {
					return "", diag(x.At(), "class %s has no constructor accepting arguments", nm.S)
				}
				_ = vals
				return obj, nil
			}
		}
		name := ""
		switch f := x.F.(type) {
		case Name:
			name = f.S
		case Field:
			if n, ok := f.X.(Name); ok {
				name = n.S + "." + f.N
			}
		}
		// Compiler-private packed writes can consume checked native integer
		// operands directly. Retain the boxed ABI for dynamic arguments and
		// catch regions. Evaluate each operand exactly once in source order.
		if g.typedEnabled && len(g.catches) == 0 && knob.CompilerRawWrites.Get() != "0" &&
			((name == "compilerPackedPush" && len(x.Args) == 2) || (name == "compilerPackedSet" && len(x.Args) == 3)) {
			buffer, err := g.expr(x.Args[0])
			if err != nil {
				return "", err
			}
			type packedOperand struct{ value, typ string }
			operands := []packedOperand{}
			raw := true
			for _, operand := range x.Args[1:] {
				v, typ, ok, err := g.nativeExpr(operand)
				if err != nil {
					return "", err
				}
				if !ok {
					v, err = g.expr(operand)
					if err != nil {
						return "", err
					}
					typ = "ptr"
				}
				if typ != "i64" {
					raw = false
				}
				operands = append(operands, packedOperand{v, typ})
			}
			symbol := "tj_compiler_packed_push"
			if name == "compilerPackedSet" {
				symbol = "tj_compiler_packed_set"
			}
			args := []string{"ptr " + buffer}
			if raw {
				symbol += "_raw"
			}
			for _, operand := range operands {
				if raw {
					args = append(args, "i64 "+operand.value)
				} else {
					v := operand.value
					if operand.typ != "ptr" {
						v = g.boxNative(v, operand.typ)
					}
					args = append(args, "ptr "+v)
				}
			}
			return g.call(symbol, args...), nil
		}
		if name == "ffiHandler" {
			if len(x.Args) != 1 {
				return "", diag(x.At(), "invalid ffiHandler")
			}
			target, ok := x.Args[0].(Name)
			if !ok {
				return "", diag(x.At(), "ffiHandler requires named function")
			}
			return g.call("tj_ffi_handler", "ptr @tj_fn_"+target.S), nil
		}
		if name == "spawn" {
			if len(x.Args) != 2 {
				return "", diag(x.At(), "invalid spawn")
			}
			n, ok := x.Args[0].(Name)
			if !ok {
				return "", diag(x.At(), "spawn requires named worker")
			}
			fn, ok := g.funcs[n.S]
			if !ok || len(fn.Params) != 1 || fn.Ret != "int" {
				return "", diag(x.At(), "invalid spawn worker")
			}
			arg, e := g.expr(x.Args[1])
			if e != nil {
				return "", e
			}
			abi := 0
			if g.typedEnabled {
				switch nativeType(fn.Params[0].Type) {
				case "i64":
					abi = 1
				case "double":
					abi = 3
				case "i1":
					abi = 4
				default:
					abi = 2
				}
			}
			return g.call("tj_task_spawn", "ptr @tj_fn_"+n.S, "ptr "+arg, fmt.Sprintf("i32 %d", abi)), nil
		}
		args := []string{}
		fnDecl, userFn := g.funcs[name]
		for i, a := range x.Args {
			if userFn && i < len(fnDecl.Params) {
				if nt := nativeType(fnDecl.Params[i].Type); nt != "" {
					nv, vt, ok, er := g.nativeExpr(a)
					if er != nil {
						return "", er
					}
					if ok {
						nv, ok = g.widenNative(nv, vt, nt)
					}
					if ok {
						args = append(args, nt+" "+nv)
						continue
					}
				}
			}
			v, e := g.expr(a)
			if e != nil {
				return "", e
			}
			if userFn && i < len(fnDecl.Params) {
				if nt := nativeType(fnDecl.Params[i].Type); g.typedEnabled && nt != "" {
					args = append(args, nt+" "+g.unboxNative(v, nt))
					continue
				}
			}
			args = append(args, "ptr "+v)
		}
		if userFn && collectionCallName(name) {
			return g.call("tj_fn_"+name, args...), nil
		}
		if spec, ok := fixedBuiltins[name]; ok {
			return g.call(spec.native, args...), nil
		}
		switch name {
		case "printError":
			return g.call("tj_print_error_fixed", fmt.Sprintf("i32 %d", len(args)), "ptr "+g.packPointers(stripPtrArgs(args))), nil
		case "bytearray":
			if len(args) == 0 {
				args = append(args, "ptr "+g.call("tj_int", "i64 0"))
			}
			return g.call("tj_bytearray", args...), nil
		case "push":
			if len(args) != 2 {
				return "", diag(x.At(), "push expects two arguments")
			}
			return g.call("tj_push", args...), nil
		case "print", "println":
			raw := make([]string, len(args))
			for i, v := range args {
				raw[i] = strings.TrimPrefix(v, "ptr ")
			}
			printFn := "tj_print_fixed_no_newline"
			if n, ok := x.F.(Name); ok && n.S == "println" {
				printFn = "tj_print_fixed"
			}
			return g.call(printFn, fmt.Sprintf("i32 %d", len(args)), "ptr "+g.packPointers(raw)), nil
		}
		if _, ok := g.funcs[name]; ok {
			return g.call("tj_fn_"+name, args...), nil
		}
		return "", diag(x.At(), "unknown function '%s'", name)
	case Array:
		vals := make([]string, 0, len(x.Items))
		for _, a := range x.Items {
			v, e := g.expr(a)
			if e != nil {
				return "", e
			}
			vals = append(vals, v)
		}
		return g.call("tj_array_fixed", fmt.Sprintf("i32 %d", len(vals)), "ptr "+g.packPointers(vals)), nil
	case MapLit:
		vals := make([]string, 0, 2*len(x.Keys))
		for i, k := range x.Keys {
			a, e := g.expr(k)
			if e != nil {
				return "", e
			}
			b, e := g.expr(x.Vals[i])
			if e != nil {
				return "", e
			}
			vals = append(vals, a, b)
		}
		return g.call("tj_map_fixed", fmt.Sprintf("i32 %d", len(x.Keys)), "ptr "+g.packPointers(vals)), nil
	case Index:
		a, e := g.expr(x.X)
		if e != nil {
			return "", e
		}
		b, e := g.expr(checkedIndexKey(x))
		if e != nil {
			return "", e
		}
		return g.call("tj_index", "ptr "+a, "ptr "+b), nil
	case Field:
		a, e := g.expr(x.X)
		if e != nil {
			return "", e
		}
		s := g.cstr(x.N)
		return g.call("tj_field", "ptr "+a, "ptr "+s), nil
	case StructLit:
		names := make([]string, 0, len(x.Fields))
		for n := range x.Fields {
			names = append(names, n)
		}
		sortStrings(names)
		args := []string{fmt.Sprintf("i32 %d", len(names))}
		for _, n := range names {
			s := g.cstr(n)
			v, e := g.expr(x.Fields[n])
			if e != nil {
				return "", e
			}
			args = append(args, "ptr "+s, "ptr "+v)
		}
		t := g.cstr(x.Type)
		raw := make([]string, len(args)-1)
		for i, v := range args[1:] {
			raw[i] = strings.TrimPrefix(v, "ptr ")
		}
		return g.call("tj_struct_fixed", "ptr "+t, args[0], "ptr "+g.packPointers(raw)), nil
	}
	return "", diag(e.At(), "unsupported expression")
}
func (g *llvmGen) stmt(s Stmt) error {
	switch x := s.(type) {
	case VarDecl:
		typ := x.Type
		if typ == "" && x.Value != nil {
			inferred := g.inferValueType(x.Value)
			// Keep boxed mutable strings typed as strings for method lowering.
			// Other mutable primitive locals retain their existing ABI behavior.
			safeMutable := false
			if call, ok := x.Value.(Call); ok {
				if n, yes := call.F.(Name); yes && n.S == "mapInt" {
					safeMutable = true
				}
			}
			if knob.InferScalarLocals.Get() == "1" {
				if _, ok := x.Value.(Lit); ok && (inferred == "int" || inferred == "bool") {
					safeMutable = true
				}
			}
			if !x.Mutable || safeMutable || nativeType(inferred) == "" || inferred == "string" {
				typ = inferred
			}
		}
		if nt := nativeType(typ); g.typedEnabled && nt != "" && x.Value != nil {
			v, vt, ok, er := g.nativeExpr(x.Value)
			if er != nil {
				return er
			}
			if ok {
				v, ok = g.widenNative(v, vt, nt)
			}
			if ok {
				slot := g.tmp()
				g.emit(fmt.Sprintf("%s = alloca %s", slot, nt))
				g.emit(fmt.Sprintf("store %s %s, ptr %s", nt, v, slot))
				g.declareSymbol(x.Name, slot, x.Binding)
				g.declareSymbolType(x.Name, typ, x.Binding)
				break
			}
		}
		v := ""
		var e error
		if x.Value != nil {
			v, e = g.expr(x.Value)
			if e != nil {
				return e
			}
		} else {
			v = g.call("tj_null")
		}
		slot := g.tmp()
		g.emit(slot + " = alloca ptr")
		g.emit("store ptr " + v + ", ptr " + slot)
		g.declareSymbol(x.Name, slot, x.Binding)
		if typ == "" {
			if call, ok := x.Value.(Call); ok {
				if nm, yes := call.F.(Name); yes {
					if _, isClass := g.classes[nm.S]; isClass {
						typ = nm.S
					}
				}
			}
		}
		if nativeType(typ) != "" {
			typ = ""
		} // boxed fallback must never be loaded as an unboxed primitive
		g.declareSymbolType(x.Name, typ, x.Binding)
	case Assign:
		if n, ok := x.Target.(Name); ok {
			slot, found := g.findName(n)
			if x.Op == ":=" && !found {
				v, e := g.expr(x.Value)
				if e != nil {
					return e
				}
				slot = g.tmp()
				g.emit(slot + " = alloca ptr")
				g.emit("store ptr " + v + ", ptr " + slot)
				g.declareSymbol(n.S, slot, n.Binding)
				typ := g.inferValueType(x.Value)
				if nativeType(typ) != "" {
					typ = ""
				}
				if call, ok := x.Value.(Call); ok {
					if nm, yes := call.F.(Name); yes {
						if _, isClass := g.classes[nm.S]; isClass {
							typ = nm.S
						}
					}
				}
				g.declareSymbolType(n.S, typ, n.Binding)
				return nil
			}
			if !found {
				return diag(x.At(), "undefined variable '%s'", n.S)
			}
			if nt := nativeType(g.findNameType(n)); g.typedEnabled && nt != "" && (x.Op == "=" || x.Op == "+=" || x.Op == "-=" || x.Op == "*=" || x.Op == "/=" || x.Op == "%=" || x.Op == "++" || x.Op == "--" || isBitwiseAssignment(x.Op)) {
				nv, vt, ok, er := g.nativeExpr(x.Value)
				if er != nil {
					return er
				}
				if ok {
					nv, ok = g.widenNative(nv, vt, nt)
				}
				if !ok {
					boxed, er := g.expr(x.Value)
					if er != nil {
						return er
					}
					nv = g.unboxNative(boxed, nt)
				}
				if x.Op != "=" {
					old := g.tmp()
					g.emit(fmt.Sprintf("%s = load %s, ptr %s", old, nt, slot))
					op := strings.TrimSuffix(x.Op, "=")
					if x.Op == "++" {
						op = "+"
					}
					if x.Op == "--" {
						op = "-"
					}
					opcode := map[string]string{"+": "add", "-": "sub", "*": "mul", "/": "sdiv", "%": "srem", "&": "and", "|": "or", "^": "xor", "<<": "shl", ">>": "ashr"}[op]
					if nt == "double" {
						opcode = map[string]string{"+": "fadd", "-": "fsub", "*": "fmul", "/": "fdiv"}[op]
					}
					if opcode == "" {
						return diag(x.At(), "unsupported compound assignment %s for %s", x.Op, nt)
					}
					if opcode == "shl" || opcode == "ashr" {
						nv = g.legacyShiftCount(nv, validLiteralShift(x.Value))
					}
					combined := g.tmp()
					if nt == "i64" && (opcode == "sdiv" || opcode == "srem") {
						helper := map[string]string{"sdiv": "div", "srem": "rem"}[opcode]
						g.emit(fmt.Sprintf("%s = call i64 @tj_int_%s(i64 %s, i64 %s)", combined, helper, old, nv))
					} else {
						g.emit(fmt.Sprintf("%s = %s %s %s, %s", combined, opcode, nt, old, nv))
					}
					nv = combined
				}
				g.emit(fmt.Sprintf("store %s %s, ptr %s", nt, nv, slot))
				return nil
			}
			v, e := g.expr(x.Value)
			if e != nil {
				return e
			}
			if x.Op == "=" {
				if nt := nativeType(g.findNameType(n)); g.typedEnabled && nt != "" {
					raw := g.unboxNative(v, nt)
					g.emit(fmt.Sprintf("store %s %s, ptr %s", nt, raw, slot))
					return nil
				}
			}
			if x.Op != "=" {
				old := g.tmp()
				g.emit(old + " = load ptr, ptr " + slot)
				op := x.Op[:len(x.Op)-1]
				if x.Op == "++" {
					op = "+"
				}
				if x.Op == "--" {
					op = "-"
				}
				os := g.cstr(op)
				v = g.call("tj_binary", "ptr "+os, "ptr "+old, "ptr "+v)
			}
			g.emit("store ptr " + v + ", ptr " + slot)
		} else {
			switch t := x.Target.(type) {
			case Index:
				a, e := g.expr(t.X)
				if e != nil {
					return e
				}
				b, e := g.expr(checkedIndexKey(t))
				if e != nil {
					return e
				}
				v, e := g.expr(x.Value)
				if e != nil {
					return e
				}
				if x.Op != "=" && x.Op != ":=" {
					old := g.call("tj_index", "ptr "+a, "ptr "+b)
					v = g.call("tj_binary", "ptr "+g.cstr(compoundAssignmentOp(x.Op)), "ptr "+old, "ptr "+v)
				}
				g.call("tj_setindex", "ptr "+a, "ptr "+b, "ptr "+v)
			case Field:
				a, e := g.expr(t.X)
				if e != nil {
					return e
				}
				v, e := g.expr(x.Value)
				if e != nil {
					return e
				}
				s := g.cstr(t.N)
				if x.Op != "=" && x.Op != ":=" {
					old := g.call("tj_field", "ptr "+a, "ptr "+s)
					v = g.call("tj_binary", "ptr "+g.cstr(compoundAssignmentOp(x.Op)), "ptr "+old, "ptr "+v)
				}
				g.call("tj_setfield", "ptr "+a, "ptr "+s, "ptr "+v)
			default:
				return diag(x.At(), "invalid assignment")
			}
		}
	case ExprStmt:
		v, e := g.expr(x.X)
		if e != nil {
			return e
		}
		g.emit("call void @tj_drop(ptr " + v + ")")
	case If:
		t, e := g.condition(x.Cond)
		if e != nil {
			return e
		}
		g.n++ // reserve unique control-flow labels
		a, b, end := fmt.Sprintf("if.then.%d", g.n+1), fmt.Sprintf("if.else.%d", g.n+1), fmt.Sprintf("if.end.%d", g.n+1)
		g.emit("br i1 " + t + ", label %" + a + ", label %" + b)
		g.terminated = true
		g.label(a)
		g.push()
		for _, q := range x.Then {
			if e := g.stmt(q); e != nil {
				return e
			}
		}
		g.pop()
		g.branch(end)
		g.label(b)
		g.push()
		for _, q := range x.Else {
			if e := g.stmt(q); e != nil {
				return e
			}
		}
		g.pop()
		g.branch(end)
		g.label(end)
	case While:
		g.n++ // reserve unique control-flow labels
		cond, body, end := fmt.Sprintf("while.cond.%d", g.n+1), fmt.Sprintf("while.body.%d", g.n+1), fmt.Sprintf("while.end.%d", g.n+1)
		g.branch(cond)
		g.label(cond)
		t, e := g.condition(x.Cond)
		if e != nil {
			return e
		}
		g.emit("br i1 " + t + ", label %" + body + ", label %" + end)
		g.terminated = true
		g.label(body)
		g.loops = append(g.loops, loopIR{end, cond})
		g.push()
		for _, q := range x.Body {
			if e := g.stmt(q); e != nil {
				return e
			}
		}
		g.pop()
		g.loops = g.loops[:len(g.loops)-1]
		g.branch(cond)
		g.label(end)
	case For:
		g.push()
		if x.Init != nil {
			if e := g.stmt(x.Init); e != nil {
				return e
			}
		}
		g.n++ // reserve unique control-flow labels
		cond, body, post, end := fmt.Sprintf("for.cond.%d", g.n+1), fmt.Sprintf("for.body.%d", g.n+1), fmt.Sprintf("for.post.%d", g.n+1), fmt.Sprintf("for.end.%d", g.n+1)
		g.branch(cond)
		g.label(cond)
		t := "true"
		if x.Cond != nil {
			var e error
			t, e = g.condition(x.Cond)
			if e != nil {
				return e
			}
		}
		g.emit("br i1 " + t + ", label %" + body + ", label %" + end)
		g.terminated = true
		g.label(body)
		g.loops = append(g.loops, loopIR{end, post})
		g.push()
		for _, q := range x.Body {
			if e := g.stmt(q); e != nil {
				return e
			}
		}
		g.pop()
		g.branch(post)
		g.label(post)
		if x.Post != nil {
			if e := g.stmt(x.Post); e != nil {
				return e
			}
		}
		g.branch(cond)
		g.loops = g.loops[:len(g.loops)-1]
		g.label(end)
		g.pop()
	case Return:
		if nt := nativeType(g.ret); g.typedEnabled && nt != "" {
			if x.X == nil {
				if nt == "double" {
					g.emit("ret double 0.0")
				} else {
					g.emit("ret " + nt + " 0")
				}
			} else {
				v, vt, ok, e := g.nativeExpr(x.X)
				if e != nil {
					return e
				}
				if ok {
					v, ok = g.widenNative(v, vt, nt)
				}
				if !ok {
					boxed, er := g.expr(x.X)
					if er != nil {
						return er
					}
					v = g.unboxNative(boxed, nt)
				}
				g.emit("ret " + nt + " " + v)
			}
		} else if x.X == nil {
			v := g.call("tj_null")
			g.emit("ret ptr " + v)
		} else {
			v, e := g.expr(x.X)
			if e != nil {
				return e
			}
			g.emit("ret ptr " + v)
		}
		g.terminated = true
	case Throw:
		v, e := g.expr(x.Value)
		if e != nil {
			return e
		}
		g.call("tj_throw", "ptr "+v)
		if !g.terminated {
			if nt := nativeType(g.ret); g.typedEnabled && nt != "" {
				if nt == "double" {
					g.emit("ret double 0.0")
				} else {
					g.emit("ret " + nt + " 0")
				}
			} else {
				g.emit("ret ptr null")
			}
			g.terminated = true
		}
	case TryCatch:
		g.n++ // reserve a label ID before entering nested try bodies
		catch := fmt.Sprintf("try.catch.%d", g.n)
		end := fmt.Sprintf("try.end.%d", g.n)
		g.catches = append(g.catches, catch)
		g.push()
		for _, q := range x.Body {
			if e := g.stmt(q); e != nil {
				return e
			}
		}
		g.pop()
		g.catches = g.catches[:len(g.catches)-1]
		g.branch(end)
		g.label(catch)
		g.push()
		errval := g.call("tj_take_error")
		slot := g.tmp()
		g.emit(slot + " = alloca ptr")
		g.emit("store ptr " + errval + ", ptr " + slot)
		g.declareSymbol(x.Name, slot, x.Binding)
		for _, q := range x.Handler {
			if e := g.stmt(q); e != nil {
				return e
			}
		}
		g.pop()
		g.branch(end)
		g.label(end)
	case Flow:
		if len(g.loops) == 0 {
			return diag(x.At(), "%s outside loop", x.Kind)
		}
		if x.Kind == "break" {
			g.branch(g.loops[len(g.loops)-1].brk)
		} else {
			g.branch(g.loops[len(g.loops)-1].cont)
		}
	}
	return nil
}

// LLVMIR compiles checked TJ source AST directly to LLVM IR; no TJ bytecode is produced.
func stripPtrArgs(args []string) []string {
	out := make([]string, 0, len(args))
	for _, a := range args {
		out = append(out, strings.TrimPrefix(a, "ptr "))
	}
	return out
}

// Emit one closed-world native dispatcher per interface method. The concrete
// object retains its original runtime type and storage; no wrapper is needed.
func (g *llvmGen) emitInterface(cl ClassDecl) {
	names := []string{}
	for name := range g.classes {
		if concreteDispatchTarget(g.classes, name, cl.Name, cl.Flavor == "interface") {
			names = append(names, name)
		}
	}
	sortStrings(names)
	for _, m := range cl.Methods {
		f := m.Fn
		symbol := cl.Name + "_" + f.Name
		if cl.Flavor != "interface" {
			symbol = virtualMethodSymbol(g.classes, cl.Name, f.Name)
			if m.Static || symbol == "" {
				continue
			}
		}
		argTypes := []string{}
		args := []string{}
		for i, a := range f.Params {
			at := nativeType(a.Type)
			if !g.typedEnabled || at == "" {
				at = "ptr"
			}
			arg := fmt.Sprintf("%s %%arg%d", at, i)
			argTypes = append(argTypes, arg)
			args = append(args, arg)
		}
		ret := nativeType(f.Ret)
		if !g.typedEnabled || ret == "" {
			ret = "ptr"
		}
		fmt.Fprintf(&g.b, "define %s @tj_method_%s(%s) {\nentry:\n", ret, symbol, strings.Join(argTypes, ", "))
		for i, name := range names {
			owner, _, _ := g.method(name, f.Name)
			symbol := g.cstr(name)
			fmt.Fprintf(&g.b, "  %%is%d = call i1 @tj_object_is(ptr %%arg0, ptr %s)\n  br i1 %%is%d, label %%impl%d, label %%next%d\nimpl%d:\n  %%result%d = call %s @tj_method_%s_%s(%s)\n  ret %s %%result%d\nnext%d:\n", i, symbol, i, i, i, i, i, ret, owner, f.Name, strings.Join(args, ", "), ret, i, i)
		}
		msg := g.cstr("invalid receiver for " + cl.Flavor + " " + cl.Name + "." + f.Name)
		fmt.Fprintf(&g.b, "  %%message = call ptr @tj_string(ptr %s)\n  %%error = call ptr @tj_throw(ptr %%message)\n", msg)
		fallback := "0"
		if ret == "ptr" {
			fallback = "%error"
		} else if ret == "double" {
			fallback = "0.0"
		}
		fmt.Fprintf(&g.b, "  ret %s %s\n}\n", ret, fallback)
	}
}

var legacyReferenceFinalize func(string, CompilerConfig, map[string][]ir.BorrowFact) (string, error)

func LLVMIR(p *Program) (string, error) {
	return LLVMIRWithConfig(p, ConfigForLevel(""))
}

func LLVMIRWithConfig(p *Program, cfg CompilerConfig) (string, error) {
	if e := Check(p); e != nil {
		return "", e
	}
	strictUnified := strictGate(knob.CompilerRequireUnified)
	strictRetained := strictGate(knob.CompilerRequireRetained)
	retain := strictGate(knob.CompilerRetainTarget)
	if (strictUnified || strictRetained) && !retain {
		return "", fmt.Errorf("unified backend required: intermediate LLVM text finalization is still active")
	}
	strictTyped := strictUnified || strictRetained || retain || strictGate(knob.CompilerRequireTyped)
	var retained retainedModule
	sourceTypes := p.checkedTypes
	// Backend selection is independent of optional optimization passes.
	if strictTyped {
		cfg.StructuredIR = true
	}
	if strictTyped && (!cfg.NativeTypes || !strictGate(knob.CompilerExtendedTyped)) {
		return "", fmt.Errorf("typed lowering required: enable extended typed optimization")
	}
	g := &llvmGen{funcs: map[string]FnDecl{}, structs: map[string]StructDecl{}, classes: map[string]ClassDecl{}, typedEnabled: cfg.NativeTypes}
	for _, s := range p.Stmts {
		switch x := s.(type) {
		case FnDecl:
			g.funcs[x.Name] = x
		case StructDecl:
			g.structs[x.Name] = x
		case ClassDecl:
			g.classes[x.Name] = x
		}
	}
	if !retain {
		g.b.WriteString("; TJ native compiler output\nsource_filename = \"tj\"\ndeclare i64 @tj_int_div(i64, i64)\ndeclare i64 @tj_int_rem(i64, i64)\ndeclare ptr @tj_null()\ndeclare ptr @tj_int(i64)\ndeclare ptr @tj_float(double)\ndeclare ptr @tj_bool(i32)\ndeclare i64 @tj_unbox_int(ptr)\ndeclare double @tj_unbox_float(ptr)\ndeclare i1 @tj_unbox_bool(ptr)\ndeclare ptr @tj_string(ptr)\ndeclare ptr @tj_string_n(ptr, i64)\ndeclare ptr @tj_unary(ptr, ptr)\ndeclare ptr @tj_binary(ptr, ptr, ptr)\ndeclare ptr @tj_binary_opcode(i32, ptr, ptr)\ndeclare i1 @tj_truth(ptr)\ndeclare ptr @tj_array_fixed(i32, ptr)\ndeclare ptr @tj_map_fixed(i32, ptr)\ndeclare ptr @tj_map_fixed_fresh(i32, ptr)\ndeclare ptr @tj_struct_fixed(ptr, i32, ptr)\ndeclare i1 @tj_object_is(ptr, ptr)\ndeclare ptr @tj_index(ptr, ptr)\ndeclare ptr @tj_field(ptr, ptr)\ndeclare i64 @tj_field_int(ptr, ptr)\ndeclare double @tj_field_float(ptr, ptr)\ndeclare i1 @tj_field_bool(ptr, ptr)\ndeclare i64 @tj_index_int(ptr, ptr)\ndeclare double @tj_index_float(ptr, ptr)\ndeclare i1 @tj_index_bool(ptr, ptr)\ndeclare ptr @tj_setindex(ptr, ptr, ptr)\ndeclare ptr @tj_setfield(ptr, ptr, ptr)\ndeclare ptr @tj_print_fixed(i32, ptr)\ndeclare ptr @tj_print_fixed_no_newline(i32, ptr)\ndeclare ptr @tj_push(ptr, ptr)\ndeclare void @tj_drop(ptr)\ndeclare ptr @tj_throw(ptr)\ndeclare i1 @tj_has_error()\ndeclare ptr @tj_take_error()\ndeclare void @tj_report_error()\ndeclare void @tj_set_args(i32, ptr)\ndeclare ptr @tj_print_error_fixed(i32, ptr)\ndeclare ptr @tj_bytearray(ptr)\ndeclare i64 @tj_compiler_packed_get_i64(ptr, ptr)\ndeclare i64 @tj_compiler_packed_len_i64(ptr)\ndeclare ptr @tj_task_spawn(ptr, ptr, i32)\ndeclare ptr @tj_ffi_handler(ptr)\ndeclare i64 @tj_map_int_i64(ptr, ptr)\n")
		g.b.WriteString(builtinLLVMDeclarations)

	}

	traceEffects := knob.StructuredSummaries.Get() == "1"
	var effectFunctions []*ir.Function
	borrowFacts := map[string][]ir.BorrowFact{}
	var structuredSigs map[string]ir.Signature
	var structuredObjects map[ir.Type]ir.ObjectSchema
	if cfg.StructuredIR && (cfg.Optimize || strictTyped) && g.typedEnabled {
		structuredObjects = map[ir.Type]ir.ObjectSchema{}
		// Reserve nominal names before resolving recursive and nested fields.
		for name := range g.structs {
			if typ := ir.ObjectType(name); typ != "" {
				structuredObjects[typ] = ir.ObjectSchema{Constructible: true}
			}
		}
		for name, cl := range g.classes {
			if typ := ir.ObjectType(name); typ != "" && (cl.Flavor == "class" || (cl.Flavor == "interface" && strictGate(knob.CompilerExtendedTyped))) {
				structuredObjects[typ] = ir.ObjectSchema{}
			}
		}
		addObject := func(name string, fields []Param, constructible bool) {
			typ := ir.ObjectType(name)
			if typ == "" {
				return
			}
			if len(fields) > structuredObjectLimit() {
				delete(structuredObjects, typ)
				return
			}
			schema := ir.ObjectSchema{Constructible: constructible}
			byName := map[string]ir.Type{}
			names := []string{}
			for _, field := range fields {
				ft := structuredType(field.Type, structuredObjects, sourceTypes)
				if !ir.ValidSymbol(field.Name) {
					delete(structuredObjects, typ)
					return
				}
				if _, exists := byName[field.Name]; exists {
					delete(structuredObjects, typ)
					return
				}
				byName[field.Name] = ft
				names = append(names, field.Name)
			}
			sortStrings(names)
			for _, n := range names {
				schema.Fields = append(schema.Fields, ir.ObjectField{Name: n, Type: byName[n]})
			}
			structuredObjects[typ] = schema
		}
		for _, st := range g.structs {
			addObject(st.Name, st.Fields, true)
		}
		for name, cl := range g.classes {
			if cl.Flavor != "class" {
				continue
			}
			fields := []Param{}
			for _, field := range g.classFields(name) {
				fields = append(fields, Param{Name: field.Name, Type: field.Type, Binding: new(int)})
			}
			addObject(name, fields, false)
		}
		// Constructor/method ABI metadata is separate from object field schemas.
		var methodArena ir.SignatureArena
		for name, cl := range g.classes {
			typ := ir.ObjectType(name)
			schema, ok := structuredObjects[typ]
			if !ok || cl.Flavor != "class" {
				continue
			}
			schema.ClassConstructible = true
			if owner, m, found := g.method(name, "init"); found {
				schema.Init = ir.MethodSignature{Symbol: owner + "_init"}
				var initParams []ir.Type
				if m.Static || m.Fn.Ret != "void" || len(m.Fn.Params) < 1 || !ir.ValidSymbol(schema.Init.Symbol) {
					schema.ClassConstructible = false
				} else {
					for _, p := range m.Fn.Params[1:] {
						t := structuredType(p.Type, structuredObjects, sourceTypes)
						if !ir.ValueType(t) {
							schema.ClassConstructible = false
							break
						}
						initParams = append(initParams, t)
					}
				}
				schema.Init.Signature = methodArena.New(initParams, ir.Void)
			}
			schema.Methods = map[string]ir.MethodSignature{}
			schema.StaticMethods = map[string]ir.MethodSignature{}
			seen := map[string]bool{}
			for current := name; current != ""; current = g.classes[current].Parent {
				for _, m := range g.classes[current].Methods {
					mn := m.Fn.Name
					if seen[mn] {
						continue
					}
					seen[mn] = true
					if m.Static && m.Visibility == "public" && strictGate(knob.CompilerExtendedTyped) {
						sig := ir.MethodSignature{Symbol: "__tj_local_static_call_" + current + "_" + mn}
						var sigParams []ir.Type
						sigResult := structuredType(m.Fn.Ret, structuredObjects, sourceTypes)
						valid := ir.ValueType(sigResult)
						for _, p := range m.Fn.Params {
							t := structuredType(p.Type, structuredObjects, sourceTypes)
							valid = valid && ir.ValueType(t)
							sigParams = append(sigParams, t)
						}
						if valid {
							sig.Signature = methodArena.New(sigParams, sigResult)
							schema.StaticMethods[mn] = sig
						}
					}
					if mn == "init" || m.Static || m.Visibility == "private" || len(m.Fn.Params) < 1 {
						continue
					}
					sig := ir.MethodSignature{Symbol: current + "_" + mn}
					var sigParams []ir.Type
					sigResult := structuredType(m.Fn.Ret, structuredObjects, sourceTypes)
					if !ir.ValidSymbol(sig.Symbol) || !ir.ValueType(sigResult) {
						continue
					}
					valid := true
					for _, p := range m.Fn.Params[1:] {
						t := structuredType(p.Type, structuredObjects, sourceTypes)
						if !ir.ValueType(t) {
							valid = false
							break
						}
						sigParams = append(sigParams, t)
					}
					if valid {
						sig.Signature = methodArena.New(sigParams, sigResult)
						if virtual := virtualMethodSymbol(g.classes, current, mn); virtual != "" {
							schema.Methods[directMethodPrefix+mn] = sig
							sig.Symbol = virtual
						}
						schema.Methods[mn] = sig
					}
				}
			}
			structuredObjects[typ] = schema
		}
		if strictGate(knob.CompilerExtendedTyped) {
			for name, cl := range g.classes {
				typ := ir.ObjectType(name)
				schema, ok := structuredObjects[typ]
				if !ok {
					continue
				}
				if cl.Flavor == "interface" {
					schema.Methods = map[string]ir.MethodSignature{}
					for _, m := range cl.Methods {
						sig := ir.MethodSignature{Symbol: name + "_" + m.Fn.Name}
						var sigParams []ir.Type
						sigResult := structuredType(m.Fn.Ret, structuredObjects, sourceTypes)
						for _, p := range m.Fn.Params[1:] {
							sigParams = append(sigParams, structuredType(p.Type, structuredObjects, sourceTypes))
						}
						sig.Signature = methodArena.New(sigParams, sigResult)
						schema.Methods[m.Fn.Name] = sig
					}
				} else {
					if cl.Parent != "" {
						schema.Parent = ir.ObjectType(cl.Parent)
					}
					for parent := cl.Parent; parent != ""; parent = g.classes[parent].Parent {
						schema.Upcasts = append(schema.Upcasts, ir.ObjectType(parent))
					}
					for contract := range g.classes {
						if implementsInterface(g.classes, name, contract) {
							schema.Upcasts = append(schema.Upcasts, ir.ObjectType(contract))
						}
					}
				}
				structuredObjects[typ] = schema
			}
		}
		structuredSigs = structuredSignatures(g.funcs, structuredObjects, sourceTypes)
		for _, schema := range structuredObjects {
			for _, sig := range schema.StaticMethods {
				if _, exists := g.funcs[sig.Symbol]; exists {
					return "", fmt.Errorf("reserved static method symbol collision")
				}
				structuredSigs[sig.Symbol] = sig.Signature
			}
		}
	}
	callOpt := ir.CallOptions{Constants: cfg.CallConstants, Specialize: cfg.CallSpecialize, Inline: cfg.CallInline}
	callTemplates := map[string]*ir.Function{}
	var clonePlan *ir.ClonePlan
	callCandidates := map[string]*ir.Function{}
	callAttempted := map[string]bool{}
	if cfg.StructuredIR && cfg.Optimize && g.typedEnabled && callOpt.Enabled() {
		var candidates []*ir.Function
		for _, stmt := range p.Stmts {
			if f, ok := stmt.(FnDecl); ok {
				sig, ok := structuredSigs[f.Name]
				if !ok || !ir.ScalarType(sig.Result()) {
					continue
				}
				scalar := true
				for _, t := range sig.Params() {
					if !ir.ScalarType(t) {
						scalar = false
						break
					}
				}
				if !scalar {
					continue
				}
				callAttempted[f.Name] = true
				if sf, ok := structuredFunction(f, structuredSigs, cfg.ScalarReplace, structuredObjects, sourceTypes, cfg.Optimize); ok {
					callCandidates[f.Name] = sf
					candidates = append(candidates, sf)
				}
			}
		}
		callTemplates = ir.ExtendCallTemplates(candidates, callOpt)
		if callOpt.Enabled() {
			clonePlan = ir.NewClonePlan(candidates, structuredSigs)
			for name := range g.funcs {
				clonePlan.Reserved[name] = true
			}
		}
	}
	privateAccessors := map[string]*ir.Function{}
	var nativeAggregateClones []*ir.Function
	if cfg.StructuredIR && cfg.Optimize && cfg.ScalarReplace && cfg.PrivateObjects && g.typedEnabled {
		var managedCandidates []*ir.Function
		boundary := knob.CompilerPrivateAggregateCalls.Get() == "1" || knob.CompilerNativeAggregateABI.Get() == "1"
		for _, stmt := range p.Stmts {
			if f, ok := stmt.(FnDecl); ok {
				sig, ok := structuredSigs[f.Name]
				factory := boundary && (structuredObjects[sig.Result()].Constructible || (knob.CompilerNativeAggregateRefs.Get() == "1" && ir.ManagedType(sig.Result()) && sig.Result() != ir.Any && sig.Result() != ir.Unit))
				if !ok || (!ir.ScalarType(sig.Result()) && !factory) {
					continue
				}
				managed := factory
				for _, t := range sig.Params() {
					if ir.ManagedType(t) {
						managed = true
						break
					}
				}
				if !managed {
					continue
				}
				callAttempted[f.Name] = true
				if sf, ok := structuredFunction(f, structuredSigs, false, structuredObjects, sourceTypes, cfg.Optimize); ok {
					callCandidates[f.Name] = sf
					managedCandidates = append(managedCandidates, sf)
				}
			}
		}
		// Only exact-owner, non-inherited bodies are considered. A stable
		// source order avoids map iteration affecting the analysis.
		for _, stmt := range p.Stmts {
			if cl, ok := stmt.(ClassDecl); ok && cl.Flavor == "class" && cl.Parent == "" {
				for _, m := range cl.Methods {
					if sf, ok := structuredPrivateMethod(cl.Name, m, structuredSigs, structuredObjects, sourceTypes, cfg.Optimize); ok {
						managedCandidates = append(managedCandidates, sf)
					}
				}
			}
		}
		privateAccessors = ir.PrivateAccessors(managedCandidates)
		if knob.CompilerNativeAggregateABI.Get() == "1" {
			nativeAggregateClones = ir.NativeAggregateClones(managedCandidates, structuredSigs, privateAccessors)
		}
	}

	for _, s := range p.Stmts {
		if f, ok := s.(FnDecl); ok {
			g.scopes = nil
			g.push()
			g.terminated = false
			g.ret = f.Ret
			params := []string{}
			argTypes := []string{}
			for j, a := range f.Params {
				at := nativeType(a.Type)
				if !g.typedEnabled {
					at = ""
				}
				if at == "" {
					at = "ptr"
				}
				argTypes = append(argTypes, fmt.Sprintf("%s %%arg%d", at, j))
			}
			retLLVM := nativeType(f.Ret)
			if !g.typedEnabled {
				retLLVM = ""
			}
			if retLLVM == "" {
				retLLVM = "ptr"
			}
			if !retain {
				fmt.Fprintf(&g.b, "define %s @tj_fn_%s(%s) {\nentry:\n", retLLVM, f.Name, strings.Join(argTypes, ", "))
			}
			if cfg.StructuredIR && (cfg.Optimize || strictTyped) && g.typedEnabled {
				sf := callCandidates[f.Name]
				delete(callCandidates, f.Name)
				if !callAttempted[f.Name] {
					sf, _ = structuredFunction(f, structuredSigs, cfg.ScalarReplace, structuredObjects, sourceTypes, cfg.Optimize)
				}
				if sf != nil {
					if traceEffects {
						effectFunctions = append(effectFunctions, sf)
					}
					extended := sf.ExtendedGraph()
					if !extended {
						sf = sf.OptimizeCalls(callTemplates, callOpt)
						if callOpt.Constants {
							sf = sf.PathConstants().ConditionalConstants()
						}
						if clonePlan != nil {
							if callOpt.Constants {
								next := clonePlan.InlineCFG(sf, true)
								if next != sf {
									sf = next.ConditionalConstants()
								}
							}
							if callOpt.Specialize {
								sf = clonePlan.Rewrite(sf)
							}
							if callOpt.Inline {
								next := clonePlan.InlineCFG(sf, false)
								if callOpt.Constants && next != sf {
									next = next.ConditionalConstants()
								}
								sf = next
							}
						}
						if cfg.ScalarReplace && callOpt.Enabled() {
							sf = sf.FlattenLinearCFG().FoldPrivateArrays()
						}
						if cfg.ScalarReplace && cfg.PrivateObjects && sf.HasManagedRoots() {
							sf = sf.ReplacePrivateObjects(privateAccessors).PromotePrivateFields().PromoteCFGArrays()
						}
					}
					if extended && cfg.ScalarReplace && cfg.PrivateObjects && sf.HasManagedRoots() {
						sf = sf.PromoteExtendedArrays().PromotePrivateFields()
					}
					// The bounded virtual interpreter explicitly supports selected runtime
					// operations on real rooted references. Keep other extended-graph
					// optimizations disabled; an unsupported operation retains the old graph.
					if extended && cfg.ScalarReplace && cfg.PrivateObjects && sf.HasManagedRoots() && knob.CompilerNativeAggregateABI.Get() == "1" && knob.CompilerNativeAggregateRefs.Get() == "1" {
						sf = sf.ReplacePrivateObjects(privateAccessors)
					}
					if cfg.Level == "-O2" && sf.HasManagedRoots() {
						sf = sf.PromotePrivateReplacements()
					}
					if (cfg.RootLiveness || (cfg.ScalarReplace && cfg.PrivateObjects)) && sf.HasManagedRoots() {
						sf = sf.ShortenRoots()
					}
					if retain {
						if e := retained.add("tj_fn_"+f.Name, retLLVM, sf, false); e != nil {
							return "", e
						}
						g.pop()
						continue
					}
					var body string
					var err error
					if sf.HasManagedRoots() {
						body, err = sf.LowerExecutableBody()
						if err == nil && directMetadata() {
							borrowFacts["tj_fn_"+f.Name] = sf.BorrowFacts()
						}
					} else {
						body, err = sf.LowerBody()
					}
					if err != nil {
						return "", err
					}
					g.b.WriteString(body)
					g.b.WriteString("}\n")
					g.pop()
					continue
				}
			}
			if knob.CompilerTypedCoverage.Get() == "1" {
				fmt.Fprintln(os.Stderr, "TJ typed fallback function="+f.Name)
			}
			if strictTyped {
				return "", fmt.Errorf("typed lowering required: %s", f.Name)
			}
			for i, a := range f.Params {
				slot := fmt.Sprintf("%%arg.slot%d", i)
				at := nativeType(a.Type)
				if !g.typedEnabled {
					at = ""
				}
				if at != "" {
					fmt.Fprintf(&g.b, "  %s = alloca %s\n  store %s %%arg%d, ptr %s\n", slot, at, at, i, slot)
				} else {
					fmt.Fprintf(&g.b, "  %s = alloca ptr\n  store ptr %%arg%d, ptr %s\n", slot, i, slot)
				}
				params = append(params, slot)
				g.declareSymbol(a.Name, slot, a.Binding)
				g.declareSymbolType(a.Name, a.Type, a.Binding)
			}
			for _, q := range f.Body {
				if e := g.stmt(q); e != nil {
					return "", e
				}
			}
			if !g.terminated {
				if retLLVM != "ptr" {
					if retLLVM == "double" {
						g.emit("ret double 0.0")
					} else {
						g.emit("ret " + retLLVM + " 0")
					}
				} else {
					v := g.call("tj_null")
					g.emit("ret ptr " + v)
				}
			}
			g.b.WriteString("}\n")
			g.pop()
		}
	}
	{
		clones := nativeAggregateClones
		if clonePlan != nil {
			clones = append(clones, clonePlan.Clones...)
		}
		for _, sf := range clones {
			if retain {
				if e := retained.add("tj_fn_"+sf.Name, string(ir.LLVMType(sf.Result())), sf, true); e != nil {
					return "", e
				}
				continue
			}
			args := []string{}
			for i, t := range sf.Params() {
				args = append(args, fmt.Sprintf("%s %%arg%d", ir.LLVMType(t), i))
			}
			fmt.Fprintf(&g.b, "define internal %s @tj_fn_%s(%s) {\nentry:\n", sf.Result(), sf.Name, strings.Join(args, ", "))
			body, err := sf.LowerBody()
			if err != nil {
				return "", err
			}
			g.b.WriteString(body)
			g.b.WriteString("}\n")
		}
	}
	for _, s := range p.Stmts {
		if cl, ok := s.(ClassDecl); ok {
			if cl.Flavor == "interface" {
				if retain {
					for _, m := range cl.Methods {
						sf, ok := structuredInterface(g, cl, m, structuredSigs, structuredObjects, sourceTypes)
						if !ok {
							return "", fmt.Errorf("typed lowering required: interface dispatch %s.%s", cl.Name, m.Fn.Name)
						}
						if e := retained.add("tj_method_"+cl.Name+"_"+m.Fn.Name, string(ir.LLVMType(sf.Result())), sf, false); e != nil {
							return "", e
						}
					}
					continue
				}
				if strictTyped {
					return "", fmt.Errorf("typed lowering required: interface dispatch %s", cl.Name)
				}
				g.emitInterface(cl)
				continue
			}
			for _, m := range cl.Methods {
				if m.Static || virtualMethodSymbol(g.classes, cl.Name, m.Fn.Name) == "" {
					continue
				}
				if retain {
					sf, ok := structuredInterface(g, cl, m, structuredSigs, structuredObjects, sourceTypes)
					if !ok {
						return "", fmt.Errorf("typed lowering required: virtual dispatch %s.%s", cl.Name, m.Fn.Name)
					}
					if e := retained.add("tj_method_"+sf.Name, string(ir.LLVMType(sf.Result())), sf, false); e != nil {
						return "", e
					}
				}
			}
			if !retain {
				g.emitInterface(cl)
			}
			for _, m := range cl.Methods {
				f := m.Fn
				g.scopes = nil
				g.types = nil
				g.push()
				g.terminated = false
				g.currentClass = cl.Name
				g.ret = f.Ret
				args := []string{}
				for i, a := range f.Params {
					at := nativeType(a.Type)
					if !g.typedEnabled {
						at = ""
					}
					if at == "" {
						at = "ptr"
					}
					args = append(args, fmt.Sprintf("%s %%arg%d", at, i))
				}
				retLLVM := nativeType(f.Ret)
				if !g.typedEnabled {
					retLLVM = ""
				}
				if retLLVM == "" {
					retLLVM = "ptr"
				}
				if !retain {
					fmt.Fprintf(&g.b, "define %s @tj_method_%s_%s(%s) {\nentry:\n", retLLVM, cl.Name, f.Name, strings.Join(args, ", "))
				}
				if strictGate(knob.CompilerExtendedTyped) && cfg.StructuredIR && (cfg.Optimize || strictTyped) && g.typedEnabled {
					if sf, ok := structuredNativeMethod(cl.Name, m, structuredSigs, structuredObjects, sourceTypes, cfg.Optimize); ok {
						if cfg.RootLiveness && sf.HasManagedRoots() {
							sf = sf.ShortenRoots()
						}
						if retain {
							if e := retained.add("tj_method_"+cl.Name+"_"+f.Name, retLLVM, sf, false); e != nil {
								return "", e
							}
							g.pop()
							g.currentClass = ""
							continue
						}
						body, err := sf.LowerExecutableBody()
						if err != nil {
							return "", err
						}
						if directMetadata() {
							borrowFacts["tj_method_"+cl.Name+"_"+f.Name] = sf.BorrowFacts()
						}
						g.b.WriteString(body)
						g.b.WriteString("}\n")
						g.pop()
						g.currentClass = ""
						continue
					}
				}
				if knob.CompilerTypedCoverage.Get() == "1" {
					fmt.Fprintln(os.Stderr, "TJ typed fallback method="+cl.Name+"_"+f.Name)
				}
				if strictTyped {
					return "", fmt.Errorf("typed lowering required: method %s_%s", cl.Name, f.Name)
				}
				for i, a := range f.Params {
					slot := fmt.Sprintf("%%arg.slot%d", i)
					at := nativeType(a.Type)
					if !g.typedEnabled {
						at = ""
					}
					if at != "" {
						fmt.Fprintf(&g.b, "  %s = alloca %s\n  store %s %%arg%d, ptr %s\n", slot, at, at, i, slot)
					} else {
						fmt.Fprintf(&g.b, "  %s = alloca ptr\n  store ptr %%arg%d, ptr %s\n", slot, i, slot)
					}
					g.declareSymbol(a.Name, slot, a.Binding)
					paramType := a.Type
					if i == 0 && a.Name == "self" {
						paramType = cl.Name
					}
					g.declareSymbolType(a.Name, paramType, a.Binding)
				}
				for _, q := range f.Body {
					if e := g.stmt(q); e != nil {
						return "", e
					}
				}
				if !g.terminated {
					if retLLVM != "ptr" {
						if retLLVM == "double" {
							g.emit("ret double 0.0")
						} else {
							g.emit("ret " + retLLVM + " 0")
						}
					} else {
						v := g.call("tj_null")
						g.emit("ret ptr " + v)
					}
				}
				g.b.WriteString("}\n")
				g.currentClass = ""
			}
		}
	}
	if retain {
		body := []Stmt{}
		for _, stmt := range p.Stmts {
			switch stmt.(type) {
			case FnDecl, StructDecl, ClassDecl:
			default:
				body = append(body, stmt)
			}
		}
		entryName := ""
		if _, hasMain := g.funcs["main"]; hasMain {
			entryName = "main"
		}
		_, hasGlobalBoot := g.funcs["__tj_local_global_boot"]
		if len(body) > 0 || hasGlobalBoot {
			name := "__tj_local_module_entry"
			if _, exists := g.funcs[name]; exists {
				return "", fmt.Errorf("reserved module entry collision")
			}
			if entryName != "" {
				body = append([]Stmt{ExprStmt{X: Call{F: Name{S: "main"}}}}, body...)
			}
			if hasGlobalBoot {
				body = append([]Stmt{ExprStmt{X: Call{F: Name{S: "__tj_local_global_boot"}}}}, body...)
			}
			structuredSigs[name] = ir.NewSignature(nil, ir.Unit)
			sf, ok := structuredFunction(FnDecl{Name: name, Ret: "void", Body: body}, structuredSigs, false, structuredObjects, sourceTypes, cfg.Optimize)
			if !ok {
				return "", fmt.Errorf("typed lowering required: executable module statement")
			}
			if e := retained.add("tj_fn_"+name, "ptr", sf, false); e != nil {
				return "", e
			}
			entryName = name
		}
		retained.entry(entryName)
		_, worker := g.funcs["__tj_compiler_render_worker"]
		_, driver := g.funcs["compileSource"]
		return retained.serialize(cfg, worker && driver)
	}
	g.scopes = nil
	g.types = nil
	g.push()
	g.terminated = false
	g.b.WriteString("define i32 @main(i32 %argc, ptr %argv) {\nentry:\n  call void @tj_set_args(i32 %argc, ptr %argv)\n")
	if _, ok := g.funcs["__tj_local_global_boot"]; ok {
		return "", fmt.Errorf("module global declarations require retained native backend")
	}
	if _, ok := g.funcs["main"]; ok {
		g.emit("%entry.result = call ptr @tj_fn_main()")
	}
	for _, s := range p.Stmts {
		switch s.(type) {
		case FnDecl, StructDecl, ClassDecl:
		default:
			if strictTyped {
				return "", fmt.Errorf("typed lowering required: executable module statement")
			}
			if e := g.stmt(s); e != nil {
				return "", e
			}
		}
	}
	if !g.terminated {
		bad := g.tmp()
		g.emit(bad + " = call i1 @tj_has_error()")
		failed, done := "main.error", "main.done"
		g.emit("br i1 " + bad + ", label %" + failed + ", label %" + done)
		g.terminated = true
		g.label(failed)
		g.emit("call void @tj_report_error()")
		g.emit("ret i32 1")
		g.terminated = true
		g.label(done)
		g.emit("ret i32 0")
	}
	g.b.WriteString("}\n")
	if traceEffects {
		effects, err := ir.AnalyzeEffects(effectFunctions)
		if err != nil {
			return "", err
		}
		for _, line := range effects.ReportLines() {
			fmt.Fprintln(os.Stderr, line)
		}
	}
	if strictUnified {
		return "", fmt.Errorf("unified backend required: intermediate LLVM text finalization is still active")
	}
	out := g.b.String()
	i := strings.Index(out, "source_filename")
	i = strings.Index(out[i:], "\n") + i
	decl := ""
	if strings.Contains(out, "@tj_compiler_string_byte_len_raw(") {
		decl += "declare i64 @tj_compiler_string_byte_len_raw(ptr)\n"
	}
	if strings.Contains(out, "@tj_compiler_string_byte_at_raw(") {
		decl += "declare i64 @tj_compiler_string_byte_at_raw(ptr, i64)\n"
	}
	if strings.Contains(out, "@tj_compiler_packed_get_raw_i64(") {
		decl += "declare i64 @tj_compiler_packed_get_raw_i64(ptr, i64)\n"
	}
	if strings.Contains(out, "@tj_compiler_packed_push_raw(") {
		decl += "declare ptr @tj_compiler_packed_push_raw(ptr, i64)\n"
	}
	if strings.Contains(out, "@tj_compiler_packed_set_raw(") {
		decl += "declare ptr @tj_compiler_packed_set_raw(ptr, i64, i64)\n"
	}
	if legacyReferenceFinalize == nil {
		return "", fmt.Errorf("historical reference finalizer is available only to Go tests")
	}
	result, err := legacyReferenceFinalize(out[:i+1]+decl+g.globals.String()+out[i+1:], cfg, borrowFacts)
	if err != nil {
		return "", err
	}
	if _, worker := g.funcs["__tj_compiler_render_worker"]; worker {
		if _, driver := g.funcs["compileSource"]; driver {
			result = strings.Replace(result, "\ndeclare void @tj_parallel_enable()\n", "\ndeclare void @tj_compiler_parallel_enable()\n", 1)
			result = strings.Replace(result, "\n  call void @tj_parallel_enable()\n", "\n  call void @tj_compiler_parallel_enable()\n", 1)
		}
	}
	return result, nil
}

func parallelRuntimeSymbol(name string) bool {
	if strings.HasPrefix(name, "tj_fn_") || strings.HasPrefix(name, "tj_method_") || strings.HasPrefix(name, "tj_gc_") || strings.HasPrefix(name, "tj_scalar_") || strings.HasPrefix(name, "tj_compiler_packed_") || name == "tj_compiler_seal_graph" || name == "tj_compiler_arena_phase" || name == "tj_compiler_array_truncate" || name == "tj_compiler_array_extend" {
		return false
	}
	switch name {
	case "tj_buffer_extend_range", "tj_buffer_extend_range_raw", "tj_buffer_extend_slice_raw":
		return false
	case "tj_len_raw", "tj_sequence_len_raw", "tj_buffer_length_raw", "tj_buffer_reserve_raw", "tj_buffer_append_raw", "tj_buffer_consume_raw", "tj_buffer_read_at_raw", "tj_buffer_write_at_raw", "tj_map_has_int_raw", "tj_map_get_int_raw", "tj_map_get_string_int_raw", "tj_struct_direct", "tj_field_set_int_raw", "tj_field_set_float_raw", "tj_field_set_bool_raw", "tj_array_int_fixed", "tj_array_float_fixed", "tj_array_bool_fixed", "tj_array_index_ref_raw", "tj_array_set_ref_raw", "tj_array_index_int_raw", "tj_array_index_float_raw", "tj_array_index_bool_raw", "tj_array_set_int_raw", "tj_array_set_float_raw", "tj_array_set_bool_raw", "tj_array_push_int_raw", "tj_array_push_float_raw", "tj_array_push_bool_raw", "tj_check_array_bounds", "tj_map_get", "tj_map_has", "tj_map_keys", "tj_map_delete", "tj_pop", "tj_remove_at", "tj_iteration_sequence", "tj_sequence_len", "tj_map_int", "tj_map_int_i64", "tj_compiler_epoch", "tj_compiler_start_workers", "tj_sync_atomic_create", "tj_sync_atomic_load", "tj_sync_atomic_add", "tj_sync_atomic_store", "tj_sync_atomic_destroy", "tj_set_args", "tj_int", "tj_float", "tj_bool", "tj_null", "tj_string", "tj_array_fixed", "tj_struct_fixed", "tj_unbox_int", "tj_unbox_float", "tj_has_error", "tj_drop", "tj_map_fixed", "tj_map_fixed_fresh", "tj_object_is", "tj_int_string", "tj_monotonic_millis", "tj_monotonic_millis_raw", "tj_unix_seconds", "tj_to_int", "tj_parse_int_checked", "tj_throw", "tj_take_error", "tj_substr", "tj_ord", "tj_is_digit", "tj_is_letter", "tj_is_space", "tj_bytes_fromhex", "tj_bytes_encode", "tj_bytes_decode", "tj_bytes_slice", "tj_bytes_concat", "tj_bytes_find", "tj_bytes_startswith", "tj_bytes_endswith", "tj_bytes_count", "tj_hex_to_text", "tj_sha1_hex":
		return false
	}
	return true
}

// Compiler-target operations on immutable inputs or fresh values. The strict
// driver configures its environment before worker admission.
func compilerWriterFreeSymbol(name string) bool {
	switch name {
	case "tj_bytearray", "tj_get_env", "tj_string_n", "tj_int_div", "tj_int_rem", "tj_compiler_string_byte_len_raw", "tj_compiler_string_byte_at_raw", "tj_compiler_string_byte_len", "tj_compiler_string_byte_at":
		return true
	}
	return false
}

func parallelObjectSymbol(symbol string, fastText bool) string {
	if !strings.HasPrefix(symbol, "tj_") || !parallelRuntimeSymbol(symbol) {
		return ""
	}
	if fastText {
		for _, name := range []string{"to_string", "split", "char_at", "lower", "upper", "str_strip", "str_lstrip", "str_rstrip", "str_lower", "str_upper", "str_capitalize", "str_startswith", "str_endswith", "str_count", "str_find", "str_isdigit", "str_isalpha", "str_isalnum", "str_isspace"} {
			if symbol == "tj_"+name {
				return "tj_parallel_" + name
			}
		}
	}
	for _, name := range []string{"binary", "binary_opcode", "truth", "unbox_bool", "tcp_poll_readable", "push", "index", "index_int", "index_float", "index_bool", "field", "field_int", "field_float", "field_bool", "setindex", "setfield", "len", "buffer_freeze", "buffer_length", "buffer_reserve_op", "buffer_append", "buffer_extend", "buffer_writeAt", "buffer_readAt", "buffer_consume", "buffer_clear", "bytes_hex", "join_strings"} {
		if symbol == "tj_"+name {
			return "tj_parallel_" + name
		}
	}
	return ""
}

// trustedInstallationFile requires a regular file at its expected canonical
// location below a trusted root. A symlink in the root itself is permitted;
// symlink redirection of installation assets is not. The owner of the root
// and its parent directories must be trusted; this is not a sandbox.
func trustedInstallationFile(root, relative string) string {
	if !filepath.IsAbs(root) {
		return ""
	}
	canonical, err := filepath.EvalSymlinks(root)
	if err != nil {
		return ""
	}
	candidate := filepath.Join(canonical, relative)
	resolved, err := filepath.EvalSymlinks(candidate)
	if err != nil || resolved != candidate {
		return ""
	}
	// Check the installation root and each descendant, not only the file.
	// Absolute ancestor locations still carry caller trust.
	safe := func(path string, directory bool) bool {
		st, err := os.Lstat(path)
		if err != nil {
			return false
		}
		return ownedAndPrivate(st) && ((directory && st.IsDir()) || (!directory && st.Mode().IsRegular()))
	}
	if !safe(canonical, true) {
		return ""
	}
	current := canonical
	parts := strings.Split(filepath.ToSlash(relative), "/")
	for i, part := range parts {
		if part == "" || part == "." || part == ".." {
			return ""
		}
		current = filepath.Join(current, part)
		if !safe(current, i != len(parts)-1) {
			return ""
		}
	}
	if current == resolved {
		return resolved
	}
	return ""
}

// nativeBuildScript never searches the project or TJ_PATH. The absolute
// explicit root is a trusted caller configuration, not a source import root.
func nativeBuildScript() string {
	resolvedExe := ""
	if exe, err := os.Executable(); err == nil {
		if resolved, err := filepath.EvalSymlinks(exe); err == nil && filepath.IsAbs(resolved) {
			resolvedExe = resolved
		}
	}
	for _, root := range nativeBuildScriptRoots(resolvedExe, knob.BuildScriptsRoot.Get()) {
		if script := trustedInstallationFile(root, "dist/scripts/link-native.sh"); script != "" {
			return script
		}
	}
	return ""
}

// Pass only explicit toolchain settings to native subprocesses. A relative
// PATH component (including an empty one) would allow project-local tools.
func nativeToolchainEnv() ([]string, error) {
	path := os.Getenv("PATH")
	if path == "" {
		return nil, fmt.Errorf("native toolchain requires an absolute PATH")
	}
	for _, dir := range strings.Split(path, string(os.PathListSeparator)) {
		if !filepath.IsAbs(dir) {
			return nil, fmt.Errorf("native toolchain PATH contains a relative or empty entry")
		}
	}
	for _, key := range []string{"TJ_CACHE_DIR", "XDG_CACHE_HOME", "TMPDIR"} {
		if value := os.Getenv(key); value != "" && !filepath.IsAbs(value) {
			return nil, fmt.Errorf("%s must be an absolute trusted path", key)
		}
	}
	result := []string{}
	for _, key := range []string{"PATH", "HOME", "TMPDIR", "SDKROOT", "DEVELOPER_DIR", "MACOSX_DEPLOYMENT_TARGET", "TJ_CACHE_DIR", "TJ_GUI_BACKEND", "WAYLAND_DISPLAY", "TJ_CACHE_MAX_MB", "TJ_NATIVE_LTO", "TJ_NATIVE_PACKED_PROFILE", "XDG_CACHE_HOME"} {
		if value := os.Getenv(key); value != "" {
			result = append(result, key+"="+value)
		}
	}
	return result, nil
}

func CompileNative(p *Program, output string) error {
	return CompileNativeOptimized(p, output, "-O3")
}

// CompileNativeOptimized selects the native optimization level while keeping
// generated GC roots and collection enabled at every level.
func CompileNativeOptimized(p *Program, output, opt string) error {
	return CompileNativeWithConfig(p, output, opt, ConfigForLevel(""))
}

func CompileNativeWithConfig(p *Program, output, opt string, cfg CompilerConfig) error {
	switch opt {
	case "-O0", "-O1", "-O2", "-O3", "-Os":
	default:
		return fmt.Errorf("unsupported optimization level: %s", opt)
	}
	if err := artifactDestination(output); err != nil {
		return err
	}
	if !filepath.IsAbs(os.TempDir()) {
		return fmt.Errorf("native build requires absolute TMPDIR")
	}
	workspace, err := os.MkdirTemp("", "tj-build-")
	if err != nil {
		return err
	}
	defer os.RemoveAll(workspace)
	staged := filepath.Join(workspace, "program")
	env, err := nativeToolchainEnv()
	if err != nil {
		return err
	}
	ir, err := LLVMIRWithConfig(p, cfg)
	if err != nil {
		return err
	}
	rt, err := runtimeSource()
	if err != nil {
		return err
	}
	if strings.Contains(ir, "call ptr @tj_gui_") || knob.NativeLTO.Get() == "1" {
		if script := nativeBuildScript(); script != "" {
			dir, e := os.MkdirTemp("", "tj-gui-build-*")
			if e != nil {
				return e
			}
			defer os.RemoveAll(dir)
			ll, c := filepath.Join(dir, "program.ll"), filepath.Join(dir, "runtime.c")
			if e = os.WriteFile(ll, []byte(ir), 0600); e != nil {
				return e
			}
			if e = os.WriteFile(c, rt, 0600); e != nil {
				return e
			}
			cmd := exec.Command("/bin/sh", script, c, ll, staged, opt)
			cmd.Env = env
			cmd.Stdout, cmd.Stderr = os.Stdout, os.Stderr
			if e = cmd.Run(); e != nil {
				return fmt.Errorf("native shared-linker build failed: %w", e)
			}
			return PublishArtifact(staged, output, 0755)
		}
		return fmt.Errorf("native GUI or LTO build requires dist/scripts/link-native.sh beside the compiler; install the TJ build scripts alongside it or set TJ_BUILD_SCRIPTS_ROOT to an absolute installation root")
	}
	cacheRoot := knob.CacheDir.Get()
	if cacheRoot == "" {
		cacheRoot, err = os.UserCacheDir()
		if err != nil {
			return err
		}
		cacheRoot = filepath.Join(cacheRoot, "tj", "objects")
	}
	if cacheRoot, err = nativeCacheRoot(cacheRoot); err != nil {
		return err
	}
	versionCmd := exec.Command("clang", "--version")
	versionCmd.Env = env
	toolchain, err := versionCmd.CombinedOutput()
	if err != nil {
		return fmt.Errorf("clang unavailable: %w", err)
	}
	keyFor := func(source []byte, kind string) string {
		h := sha256.New()
		fmt.Fprintf(h, "tj-cache-v5\x00%s\x00%s\x00%s\x00%s\x00", kind, opt, runtime.GOOS, runtime.GOARCH)
		h.Write(toolchain)
		for _, name := range []string{"SDKROOT", "DEVELOPER_DIR", "MACOSX_DEPLOYMENT_TARGET"} {
			fmt.Fprintf(h, "%s=%s\x00", name, os.Getenv(name))
		}
		h.Write([]byte{0})
		h.Write(source)
		return hex.EncodeToString(h.Sum(nil))
	}
	llObj := filepath.Join(cacheRoot, keyFor([]byte(ir), "llvm")+".ll.index")
	compilerCache := strings.Contains(ir, "call void @tj_compiler_parallel_enable(")
	rtKind := "runtime"
	if compilerCache {
		rtKind = "runtime-compiler-cache"
	}
	packedProfile := knob.NativePackedProfile.Get()
	if packedProfile != "" && packedProfile != "0" && packedProfile != "1" {
		return fmt.Errorf("TJ_NATIVE_PACKED_PROFILE must be 0 or 1")
	}
	if packedProfile == "0" {
		rtKind += "-no-packed-profile"
	}
	rtObj := filepath.Join(cacheRoot, keyFor(rt, rtKind)+".runtime.index")
	compile := func(source []byte, ext, index string) (string, error) {
		if _, e := os.Lstat(index); e == nil {
			blob, le := objectCacheLookup(index)
			if le == nil {
				return blob, nil
			}
			if !errors.Is(le, errStaleCacheEntry) {
				return "", le
			}
			// A corrupt or partly evicted entry is a miss: drop it and rebuild.
			if re := os.Remove(index); re != nil && !os.IsNotExist(re) {
				return "", re
			}
		} else if !os.IsNotExist(e) {
			return "", e
		}
		dir, e := os.MkdirTemp(cacheRoot, ".compile-*")
		if e != nil {
			return "", e
		}
		defer os.RemoveAll(dir)
		input, tempObj := filepath.Join(dir, "source"+ext), filepath.Join(dir, "result.o")
		if e = os.WriteFile(input, source, 0600); e != nil {
			return "", e
		}
		args := []string{"-Wno-override-module", opt, "-ffunction-sections", "-fdata-sections", "-c", input, "-o", tempObj}
		if ext == ".c" && compilerCache {
			args = append(args, "-DTJ_COMPILER_VALUE_CACHE_BUILD")
		}
		if ext == ".c" && packedProfile == "0" {
			args = append(args, "-DTJ_DISABLE_PACKED_PROFILE")
		}
		cmd := exec.Command("clang", args...)
		cmd.Env = env
		if b, ce := cmd.CombinedOutput(); ce != nil {
			return "", fmt.Errorf("clang %s compilation failed: %w\n%s", ext, ce, b)
		}
		return objectCachePublish(index, tempObj)
	}
	if llObj, err = compile([]byte(ir), ".ll", llObj); err != nil {
		return err
	}
	if rtObj, err = compile(rt, ".c", rtObj); err != nil {
		return err
	}
	gcFlag := "-Wl,--gc-sections"
	if runtime.GOOS == "darwin" {
		gcFlag = "-Wl,-dead_strip"
	}
	linkArgs := []string{opt, gcFlag, llObj, rtObj, "-pthread"}
	if runtime.GOOS == "linux" {
		linkArgs = append(linkArgs, "-ldl", "-lm")
	}
	linkArgs = append(linkArgs, "-o", staged)
	cmd := exec.Command("clang", linkArgs...)
	cmd.Env = env
	if b, e := cmd.CombinedOutput(); e != nil {
		return fmt.Errorf("clang link failed: %w\n%s", e, b)
	}
	return PublishArtifact(staged, output, 0755)
}
