package tj

import (
	"bytes"
	"encoding/gob"
)

// Bytecode v2 is a flat, instruction-level TJ program. Functions own independent
// instruction streams; jumps are instruction offsets, never source-language ASTs.
type OpCode uint8

const (
	OpConst OpCode = iota + 1
	OpLoad
	OpDeclare
	OpStore
	OpPop
	OpUnary
	OpBinary
	OpCall
	OpMakeArray
	OpMakeMap
	OpMakeStruct
	OpIndex
	OpField
	OpJump
	OpJumpFalse
	OpJumpTrue
	OpReturn
	OpEnterScope
	OpLeaveScope
	OpBreak
	OpContinue
	OpSetIndex
	OpSetField
	OpDup
	OpTry
	OpEndTry
	OpThrow
)

type Instruction struct {
	Op    OpCode
	A, B  int
	S     string
	V     TJValue
	Type  string
	Text  string
	Names []string
	P     Pos
}
type FunctionCode struct {
	Name   string
	Params []Param
	Ret    string
	Code   []Instruction
}
type Bytecode struct {
	Version   uint16
	Main      []Instruction
	Functions []FunctionCode
	Structs   []StructDecl
}

func MarshalBytecode(b *Bytecode) ([]byte, error) {
	var out bytes.Buffer
	err := gob.NewEncoder(&out).Encode(b)
	return out.Bytes(), err
}
func UnmarshalBytecode(data []byte) (*Bytecode, error) {
	var b Bytecode
	if err := gob.NewDecoder(bytes.NewReader(data)).Decode(&b); err != nil {
		return nil, err
	}
	if b.Version != 2 {
		return nil, diag(Pos{1, 1}, "unsupported TJ bytecode version %d (expected 2)", b.Version)
	}
	return &b, nil
}

type loopPatch struct {
	breaks         []int
	continues      []int
	continueTarget int
	breakDepth     int
	continueDepth  int
}
type codeBuilder struct {
	code       []Instruction
	loops      []*loopPatch
	scopeDepth int
}

func (c *codeBuilder) emit(i Instruction) int { c.code = append(c.code, i); return len(c.code) - 1 }
func (c *codeBuilder) patch(at, target int)   { c.code[at].A = target }
func (c *codeBuilder) expr(x Expr) error {
	switch q := x.(type) {
	case Lit:
		in := Instruction{Op: OpConst, V: literalValue(q.V), P: q.At()}
		if str, ok := q.V.(string); ok {
			in.Text = str
		}
		c.emit(in)
	case Name:
		c.emit(Instruction{Op: OpLoad, S: q.S, P: q.At()})
	case Unary:
		if e := c.expr(q.X); e != nil {
			return e
		}
		c.emit(Instruction{Op: OpUnary, S: q.Op, P: q.At()})
	case Binary:
		if e := c.expr(q.L); e != nil {
			return e
		}
		if q.Op == "&&" || q.Op == "||" { // short circuit while preserving a boolean result
			if q.Op == "||" {
				jump := c.emit(Instruction{Op: OpJumpTrue, A: -1, P: q.At()})
				if e := c.expr(q.R); e != nil {
					return e
				}
				end := c.emit(Instruction{Op: OpJump, A: -1, P: q.At()})
				c.patch(jump, len(c.code))
				c.emit(Instruction{Op: OpConst, V: BoolValue(true), P: q.At()})
				c.patch(end, len(c.code))
				return nil
			}
			jump := c.emit(Instruction{Op: OpJumpFalse, A: -1, P: q.At()})
			if e := c.expr(q.R); e != nil {
				return e
			}
			end := c.emit(Instruction{Op: OpJump, A: -1, P: q.At()})
			c.patch(jump, len(c.code))
			c.emit(Instruction{Op: OpConst, V: BoolValue(false), P: q.At()})
			c.patch(end, len(c.code))
			return nil
		}
		if e := c.expr(q.R); e != nil {
			return e
		}
		c.emit(Instruction{Op: OpBinary, S: q.Op, P: q.At()})
	case Call:
		name := ""
		switch f := q.F.(type) {
		case Name:
			name = f.S
		case Field:
			if n, ok := f.X.(Name); ok {
				name = n.S + "." + f.N
			}
			// String methods receive their string value as an explicit first argument.
			if _, ok := f.X.(Name); ok { /* resolved below from static receiver type */
			}
		}
		if f, ok := q.F.(Field); ok {
			// String method names are namespaced to avoid collisions with user functions.
			if n, yes := f.X.(Name); yes && n.S == "bytes" && f.N == "fromhex" {
				name = "bytesFromHex"
			} else {
				if e := c.expr(f.X); e != nil {
					return e
				}
				name = "__string_" + f.N
			}
		}
		if name == "" {
			return diag(q.At(), "only named functions can be called")
		}
		if name == "spawn" {
			if len(q.Args) != 2 {
				return diag(q.At(), "spawn expects worker and argument")
			}
			fn, ok := q.Args[0].(Name)
			if !ok {
				return diag(q.At(), "spawn requires named worker")
			}
			c.emit(Instruction{Op: OpConst, V: literalValue(fn.S), Text: fn.S, P: q.At()})
			if e := c.expr(q.Args[1]); e != nil {
				return e
			}
			c.emit(Instruction{Op: OpCall, S: "__tj_spawn", A: 2, P: q.At()})
			return nil
		}
		for _, a := range q.Args {
			if e := c.expr(a); e != nil {
				return e
			}
		}
		argc := len(q.Args)
		if len(name) >= 9 && name[:9] == "__string_" {
			argc++
		}
		c.emit(Instruction{Op: OpCall, S: name, A: argc, P: q.At()})
	case Array:
		for _, a := range q.Items {
			if e := c.expr(a); e != nil {
				return e
			}
		}
		c.emit(Instruction{Op: OpMakeArray, A: len(q.Items), P: q.At()})
	case MapLit:
		for i, k := range q.Keys {
			if e := c.expr(k); e != nil {
				return e
			}
			if e := c.expr(q.Vals[i]); e != nil {
				return e
			}
		}
		c.emit(Instruction{Op: OpMakeMap, A: len(q.Keys), P: q.At()})
	case Index:
		if e := c.expr(q.X); e != nil {
			return e
		}
		if e := c.expr(checkedIndexKey(q)); e != nil {
			return e
		}
		c.emit(Instruction{Op: OpIndex, P: q.At()})
	case Field:
		if e := c.expr(q.X); e != nil {
			return e
		}
		c.emit(Instruction{Op: OpField, S: q.N, P: q.At()})
	case StructLit:
		names := make([]string, 0, len(q.Fields))
		for n := range q.Fields {
			names = append(names, n)
		} // stable field ordering
		sortStrings(names)
		for _, n := range names {
			if e := c.expr(q.Fields[n]); e != nil {
				return e
			}
		}
		c.emit(Instruction{Op: OpMakeStruct, S: q.Type, A: len(names), Names: names, P: q.At()})
	default:
		return diag(x.At(), "cannot compile expression %T", x)
	}
	return nil
}
func sortStrings(a []string) {
	for i := 1; i < len(a); i++ {
		for j := i; j > 0 && a[j] < a[j-1]; j-- {
			a[j], a[j-1] = a[j-1], a[j]
		}
	}
}
func (c *codeBuilder) scoped(ss []Stmt) error {
	c.emit(Instruction{Op: OpEnterScope})
	c.scopeDepth++
	if err := c.stmts(ss); err != nil {
		return err
	}
	c.emit(Instruction{Op: OpLeaveScope})
	c.scopeDepth--
	return nil
}
func (c *codeBuilder) stmts(ss []Stmt) error {
	for _, s := range ss {
		if e := c.stmt(s); e != nil {
			return e
		}
	}
	return nil
}

// Empty denotes plain assignment, preserving the old serialized instructions.
func compoundAssignmentOp(op string) string {
	switch op {
	case "++", "+=":
		return "+"
	case "--", "-=":
		return "-"
	case "*=":
		return "*"
	case "/=":
		return "/"
	case "%=":
		return "%"
	case "&=", "|=", "^=", "<<=", ">>=":
		return op[:len(op)-1]
	}
	return ""
}

func (c *codeBuilder) stmt(s Stmt) error {
	switch q := s.(type) {
	case VarDecl:
		if q.Value != nil {
			if e := c.expr(q.Value); e != nil {
				return e
			}
		} else {
			c.emit(Instruction{Op: OpConst, P: q.At()})
		}
		c.emit(Instruction{Op: OpDeclare, S: q.Name, A: boolInt(q.Mutable), B: 0, Type: q.Type, P: q.At()})
	case Assign:
		if n, ok := q.Target.(Name); ok {
			if q.Op == ":=" {
				if e := c.expr(q.Value); e != nil {
					return e
				}
				c.emit(Instruction{Op: OpDeclare, S: n.S, A: 1, P: q.At()})
			} else {
				if q.Op != "=" {
					c.emit(Instruction{Op: OpLoad, S: n.S, P: q.At()})
					if e := c.expr(q.Value); e != nil {
						return e
					}
					op := q.Op[:len(q.Op)-1]
					if q.Op == "++" {
						op = "+"
					}
					if q.Op == "--" {
						op = "-"
					}
					c.emit(Instruction{Op: OpBinary, S: op, P: q.At()})
				} else if e := c.expr(q.Value); e != nil {
					return e
				}
				c.emit(Instruction{Op: OpStore, S: n.S, P: q.At()})
			}
		} else {
			compound := compoundAssignmentOp(q.Op)
			if q.Op != "=" && compound == "" {
				return diag(q.At(), "invalid aggregate assignment operator")
			}
			switch t := q.Target.(type) {
			case Index:
				if e := c.expr(t.X); e != nil {
					return e
				}
				if e := c.expr(checkedIndexKey(t)); e != nil {
					return e
				}
				if e := c.expr(q.Value); e != nil {
					return e
				}
				c.emit(Instruction{Op: OpSetIndex, Text: compound, P: q.At()})
			case Field:
				if e := c.expr(t.X); e != nil {
					return e
				}
				if e := c.expr(q.Value); e != nil {
					return e
				}
				c.emit(Instruction{Op: OpSetField, S: t.N, Text: compound, P: q.At()})
			default:
				return diag(q.At(), "invalid assignment target")
			}
		}
	case ExprStmt:
		if e := c.expr(q.X); e != nil {
			return e
		}
		c.emit(Instruction{Op: OpPop, P: q.At()})
	case If:
		if e := c.expr(q.Cond); e != nil {
			return e
		}
		jf := c.emit(Instruction{Op: OpJumpFalse, A: -1, P: q.At()})
		if e := c.scoped(q.Then); e != nil {
			return e
		}
		if len(q.Else) > 0 {
			je := c.emit(Instruction{Op: OpJump, A: -1, P: q.At()})
			c.patch(jf, len(c.code))
			if e := c.scoped(q.Else); e != nil {
				return e
			}
			c.patch(je, len(c.code))
		} else {
			c.patch(jf, len(c.code))
		}
	case While:
		start := len(c.code)
		if e := c.expr(q.Cond); e != nil {
			return e
		}
		jf := c.emit(Instruction{Op: OpJumpFalse, A: -1, P: q.At()})
		depth := c.scopeDepth
		lp := &loopPatch{continueTarget: start, breakDepth: depth, continueDepth: depth}
		c.loops = append(c.loops, lp)
		if e := c.scoped(q.Body); e != nil {
			return e
		}
		c.emit(Instruction{Op: OpJump, A: start, P: q.At()})
		end := len(c.code)
		c.patch(jf, end)
		for _, at := range lp.breaks {
			c.patch(at, end)
		}
		c.loops = c.loops[:len(c.loops)-1]
	case For:
		outerDepth := c.scopeDepth
		c.emit(Instruction{Op: OpEnterScope, P: q.At()})
		c.scopeDepth++
		if q.Init != nil {
			if e := c.stmt(q.Init); e != nil {
				return e
			}
		}
		start := len(c.code)
		if q.Cond != nil {
			if e := c.expr(q.Cond); e != nil {
				return e
			}
		} else {
			c.emit(Instruction{Op: OpConst, V: BoolValue(true), P: q.At()})
		}
		jf := c.emit(Instruction{Op: OpJumpFalse, A: -1, P: q.At()})
		lp := &loopPatch{continueTarget: -1, breakDepth: outerDepth, continueDepth: c.scopeDepth}
		c.loops = append(c.loops, lp)
		if e := c.scoped(q.Body); e != nil {
			return e
		}
		post := len(c.code)
		lp.continueTarget = post
		for _, at := range lp.continues {
			c.patch(at, post)
		}
		if q.Post != nil {
			if e := c.stmt(q.Post); e != nil {
				return e
			}
		}
		c.emit(Instruction{Op: OpJump, A: start, P: q.At()})
		leave := len(c.code)
		c.patch(jf, leave)
		c.emit(Instruction{Op: OpLeaveScope, P: q.At()})
		c.scopeDepth--
		end := len(c.code)
		for _, at := range lp.breaks {
			c.patch(at, end)
		}
		c.loops = c.loops[:len(c.loops)-1]
	case Return:
		if q.X != nil {
			if e := c.expr(q.X); e != nil {
				return e
			}
		} else {
			c.emit(Instruction{Op: OpConst, P: q.At()})
		}
		c.emit(Instruction{Op: OpReturn, P: q.At()})
	case Flow:
		if len(c.loops) == 0 {
			return diag(q.At(), "%s outside loop", q.Kind)
		}
		lp := c.loops[len(c.loops)-1]
		if q.Kind == "break" {
			at := c.emit(Instruction{Op: OpJump, A: -1, B: c.scopeDepth - lp.breakDepth, P: q.At()})
			lp.breaks = append(lp.breaks, at)
		} else {
			at := c.emit(Instruction{Op: OpJump, A: lp.continueTarget, B: c.scopeDepth - lp.continueDepth, P: q.At()})
			if lp.continueTarget < 0 {
				lp.continues = append(lp.continues, at)
			}
		}
	case Throw:
		if e := c.expr(q.Value); e != nil {
			return e
		}
		c.emit(Instruction{Op: OpThrow, P: q.At()})
	case TryCatch:
		start := c.emit(Instruction{Op: OpTry, A: -1, P: q.At()})
		if e := c.scoped(q.Body); e != nil {
			return e
		}
		c.code[start].B = len(c.code)
		c.emit(Instruction{Op: OpEndTry, P: q.At()})
		skip := c.emit(Instruction{Op: OpJump, A: -1, P: q.At()})
		c.patch(start, len(c.code))
		c.emit(Instruction{Op: OpEnterScope, P: q.At()})
		c.scopeDepth++
		c.emit(Instruction{Op: OpDeclare, S: q.Name, Type: "any", P: q.At()})
		for _, st := range q.Handler {
			if e := c.stmt(st); e != nil {
				return e
			}
		}
		c.emit(Instruction{Op: OpLeaveScope, P: q.At()})
		c.scopeDepth--
		c.patch(skip, len(c.code))
	case FnDecl, StructDecl:
		return nil
	default:
		return diag(s.At(), "cannot compile statement %T", s)
	}
	return nil
}
func literalValue(v any) TJValue {
	switch x := v.(type) {
	case nil:
		return NullValue()
	case bool:
		return BoolValue(x)
	case int:
		return IntValue(int64(x))
	case int64:
		return IntValue(x)
	case float64:
		return FloatValue(x)
	case string:
		return TJValue{Tag: ValueString}
	default:
		return NullValue()
	}
}
func boolInt(b bool) int {
	if b {
		return 1
	}
	return 0
}
func Compile(p *Program) (*Bytecode, error) {
	if e := Check(p); e != nil {
		return nil, e
	}
	b := &Bytecode{Version: 2}
	main := &codeBuilder{}
	for _, s := range p.Stmts {
		switch q := s.(type) {
		case FnDecl:
			fc := &codeBuilder{}
			if e := fc.stmts(q.Body); e != nil {
				return nil, e
			}
			fc.emit(Instruction{Op: OpConst, P: q.At()})
			fc.emit(Instruction{Op: OpReturn, P: q.At()})
			b.Functions = append(b.Functions, FunctionCode{Name: q.Name, Params: q.Params, Ret: q.Ret, Code: fc.code})
		case StructDecl:
			b.Structs = append(b.Structs, q)
		default:
			if e := main.stmt(s); e != nil {
				return nil, e
			}
		}
	}
	b.Main = OptimizeInstructions(main.code)
	for i := range b.Functions {
		b.Functions[i].Code = OptimizeInstructions(b.Functions[i].Code)
	}
	return b, nil
}

// OptimizeInstructions performs safe local bytecode optimizations. It folds
// adjacent primitive constants and removes jumps whose target is the next
// instruction. Source positions are retained on folded instructions.
func OptimizeInstructions(code []Instruction) []Instruction {
	out := make([]Instruction, 0, len(code))
	for i := 0; i < len(code); i++ {
		if i+2 < len(code) && code[i].Op == OpConst && code[i+1].Op == OpConst && code[i+2].Op == OpBinary {
			a, aok := code[i].V, code[i].V.Tag == ValueInt
			b, bok := code[i+1].V, code[i+1].V.Tag == ValueInt
			if aok && bok {
				if folded, err := applyTJBinary(code[i+2].S, a, b, nil); err == nil {
					out = append(out, Instruction{Op: OpConst, V: folded, P: code[i+2].P})
					i += 2
					continue
				}
			}
		}
		in := code[i]
		if (in.Op == OpJump || in.Op == OpJumpTrue || in.Op == OpJumpFalse) && in.A == i+1 {
			continue
		}
		out = append(out, in)
	}
	return out
}
func Execute(p *Program) error {
	b, e := Compile(p)
	if e != nil {
		return e
	}
	return RunBytecode(b)
}
