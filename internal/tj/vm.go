package tj

import (
	"context"
	"crypto/rand"
	"crypto/sha1"
	"encoding/binary"
	"encoding/hex"
	"fmt"
	"io"
	"net"
	"net/http"
	"os"
	"path/filepath"
	"reflect"
	"strconv"
	"strings"
	"sync"
	"syscall"
	"time"
	"unicode/utf8"

	"tjlang/internal/tj/knob"
)

func tjFdSet(s *syscall.FdSet, fd int) {
	a := reflect.ValueOf(s).Elem().FieldByName("Bits")
	width := a.Type().Elem().Bits()
	v := a.Index(fd / width)
	v.SetInt(v.Int() | int64(uint64(1)<<uint(fd%width)))
}
func tjFdIsSet(s *syscall.FdSet, fd int) bool {
	a := reflect.ValueOf(s).Elem().FieldByName("Bits")
	width := a.Type().Elem().Bits()
	return uint64(a.Index(fd/width).Int())&(uint64(1)<<uint(fd%width)) != 0
}

var vmProcessStart = time.Now()

type vmSignal struct {
	k string
	v TJValue
}

func (s vmSignal) Error() string { return s.k }

// The interpreter uses cooperative fibers. Only one fiber owns the VM at
// any instant; suspended fiber stacks and channel messages are GC roots.
type vmTask struct {
	function    string
	arg, result TJValue
	err         error
	done        bool
	cancelled   bool
	fiber       *vmFiber
}
type VM struct {
	connMu                  sync.Mutex
	conns                   map[int]net.Conn
	connPending             map[int][]byte
	nextConn                int
	dialing                 map[int]context.CancelFunc
	module                  []Instruction
	funcs                   map[string]FunctionCode
	structs                 map[string]map[string]string
	memory                  *TJMemory
	globals                 TJValue
	moduleGlobals           map[int64]TJValue
	steps                   int
	mainFiber, currentFiber *vmFiber
	nextReady               uint64
	syncObjects             map[int64]*vmSync
	nextSync                int64
	netJobs                 map[int64]*vmNetJob
	nextNetJob              int64
	seedAsync               *asyncSeedBatch
	seedRetired             []*asyncSeedBatch
	tasks                   map[int64]*vmTask
	nextTask                int64
	buildTempDir            string
}

func NewVM(b *Bytecode) (*VM, error) {
	if b == nil || b.Version != 2 {
		return nil, diag(Pos{1, 1}, "unsupported TJ bytecode version")
	}
	v := &VM{funcs: map[string]FunctionCode{}, structs: map[string]map[string]string{}, memory: NewTJMemory()}
	v.conns = make(map[int]net.Conn)
	v.connPending = make(map[int][]byte)
	v.dialing = make(map[int]context.CancelFunc)
	v.nextConn = 1000
	v.mainFiber = &vmFiber{state: vmRunning, resume: make(chan bool)}
	v.currentFiber = v.mainFiber
	v.globals = v.memory.NewFrame(NullValue())
	for _, f := range b.Functions {
		v.funcs[f.Name] = f
	}
	for _, s := range b.Structs {
		m := map[string]string{}
		for _, f := range s.Fields {
			m[f.Name] = f.Type
		}
		v.structs[s.Name] = m
	}
	v.module = b.Main
	return v, nil
}
func RunBytecode(b *Bytecode) error {
	v, e := NewVM(b)
	if e != nil {
		return e
	}
	return v.Run()
}
func (v *VM) uncaught(e error) error {
	if sig, ok := e.(vmSignal); ok && sig.k == "throw" {
		return fmt.Errorf("TJ uncaught error: %s", v.memory.StringConversion(sig.v))
	}
	return e
}
func (v *VM) closeConnections() {
	v.connMu.Lock()
	defer v.connMu.Unlock()
	for id, cancel := range v.dialing {
		cancel()
		delete(v.dialing, id)
	}
	for id, c := range v.conns {
		c.Close()
		delete(v.conns, id)
	}
	clear(v.connPending)
}
func (v *VM) Run() error {
	defer func() {
		if v.buildTempDir != "" {
			_ = os.Remove(filepath.Join(v.buildTempDir, "program.ll"))
			_ = os.Remove(filepath.Join(v.buildTempDir, "program"))
			_ = os.Remove(v.buildTempDir)
			v.buildTempDir = ""
		}
	}()
	defer v.closeConnections()
	defer v.cancelTasks()
	defer v.cancelAsyncSeed()
	defer v.cancelNetJobs()
	if _, ok := v.funcs["__tj_local_global_boot"]; ok {
		if _, e := v.call("__tj_local_global_boot", nil, Pos{1, 1}); e != nil {
			return v.uncaught(e)
		}
		if _, ok := v.funcs["main"]; ok {
			if _, e := v.call("main", nil, Pos{1, 1}); e != nil {
				return v.uncaught(e)
			}
		}
		_, e := v.run(v.module, v.globals)
		return v.uncaught(e)
	}
	if _, e := v.run(v.module, v.globals); e != nil {
		return v.uncaught(e)
	}
	if _, ok := v.funcs["main"]; ok {
		_, e := v.call("main", nil, Pos{1, 1})
		return v.uncaught(e)
	}
	return nil
}
func (v *VM) tick(p Pos) error {
	v.steps++
	if v.steps > 2_000_000 {
		return diag(p, "execution limit exceeded (possible infinite loop)")
	}
	return nil
}
func (v *VM) roots(extra []TJValue) []TJValue {
	r := make([]TJValue, 0, 16+len(extra))
	r = append(r, v.globals)
	for _, value := range v.moduleGlobals {
		r = append(r, value)
	}
	r = append(r, extra...)
	appendFiber := func(f *vmFiber) {
		if f == nil {
			return
		}
		for _, s := range f.stacks {
			r = append(r, s...)
		}
		r = append(r, f.frames...)
		for _, args := range f.calls {
			r = append(r, args...)
		}
	}
	appendFiber(v.mainFiber)
	for _, task := range v.tasks {
		appendFiber(task.fiber)
		r = append(r, task.arg, task.result)
		if sig, ok := task.err.(vmSignal); ok {
			r = append(r, sig.v)
		}
	}
	for _, object := range v.syncObjects {
		r = append(r, object.values...)
	}
	return r
}
func (v *VM) maybeCollect() { v.memory.MaybeCollect(v.roots(nil)) }
func (v *VM) lookup(frame TJValue, name string) (TJValue, bool) {
	for f := frame; f.Tag == ValueObject; {
		o, ok := v.memory.Object(f)
		if !ok || o.Kind != ObjectFrame {
			break
		}
		if c, yes := o.Fields[name]; yes {
			co, ok := v.memory.Object(c)
			if ok && co.Kind == ObjectCell && len(co.Array) > 0 {
				return co.Array[0], true
			}
		}
		f = o.Parent
	}
	return NullValue(), false
}
func (v *VM) findCell(frame TJValue, name string) (TJValue, bool) {
	for f := frame; f.Tag == ValueObject; {
		o, ok := v.memory.Object(f)
		if !ok || o.Kind != ObjectFrame {
			break
		}
		if c, yes := o.Fields[name]; yes {
			return c, true
		}
		f = o.Parent
	}
	return NullValue(), false
}
func (v *VM) run(code []Instruction, frame TJValue) (TJValue, error) {
	fiber := v.currentFiber
	stack := make([]TJValue, 0, 32)
	fiber.stacks = append(fiber.stacks, stack)
	fiber.frames = append(fiber.frames, frame)
	defer func() {
		fiber.stacks = fiber.stacks[:len(fiber.stacks)-1]
		fiber.frames = fiber.frames[:len(fiber.frames)-1]
	}()
	push := func(x TJValue) {
		stack = append(stack, x)
		fiber.stacks[len(fiber.stacks)-1] = stack
		v.maybeCollect()
	}
	pop := func() (TJValue, error) {
		if len(stack) == 0 {
			return NullValue(), fmt.Errorf("VM stack underflow")
		}
		i := len(stack) - 1
		x := stack[i]
		stack = stack[:i]
		fiber.stacks[len(fiber.stacks)-1] = stack
		return x, nil
	}
	type handler struct {
		start, end, target, stackDepth int
		frame                          TJValue
	}
	var handlers []handler
	ip := 0
	execute := func() (TJValue, error) {
		for ip < len(code) {
			// A structured break/continue may jump out of a try without visiting
			// OpEndTry; discard precisely the exited handlers.
			for len(handlers) > 0 {
				h := handlers[len(handlers)-1]
				if ip >= h.start && ip <= h.end {
					break
				}
				handlers = handlers[:len(handlers)-1]
			}
			in := code[ip]
			ip++
			if e := v.tick(in.P); e != nil {
				return NullValue(), e
			}
			switch in.Op {
			case OpConst:
				x := in.V
				if x.Tag == ValueString {
					x = v.memory.StringValue(in.Text)
				}
				push(x)
			case OpLoad:
				x, ok := v.lookup(frame, in.S)
				if !ok {
					return NullValue(), diag(in.P, "undefined variable '%s'", in.S)
				}
				push(x)
			case OpDeclare:
				x, e := pop()
				if e != nil {
					return NullValue(), e
				}
				fo, _ := v.memory.Object(frame)
				if _, ok := fo.Fields[in.S]; ok {
					return NullValue(), diag(in.P, "'%s' is already declared in this scope", in.S)
				}
				if in.Type != "" {
					if x.Tag == ValueNull {
						x = defaultTJValue(v.memory, in.Type)
					}
					if e = checkTJValueType(v.memory, x, in.Type); e != nil {
						return NullValue(), diag(in.P, "cannot initialize %s '%s': %v", in.Type, in.S, e)
					}
				}
				c := v.memory.NewCell(x, in.A != 0, in.Type)
				fo.Fields[in.S] = c
				v.maybeCollect()
			case OpStore:
				x, e := pop()
				if e != nil {
					return NullValue(), e
				}
				c, ok := v.findCell(frame, in.S)
				if !ok {
					return NullValue(), diag(in.P, "undefined variable '%s'", in.S)
				}
				co, ok := v.memory.Object(c)
				if !ok || co.Kind != ObjectCell {
					return NullValue(), diag(in.P, "invalid variable cell")
				}
				if !co.Mutable {
					return NullValue(), diag(in.P, "cannot assign to immutable let variable '%s'", in.S)
				}
				if co.DeclaredType != "" {
					if e = checkTJValueType(v.memory, x, co.DeclaredType); e != nil {
						return NullValue(), diag(in.P, "type mismatch assigning to '%s': %v", in.S, e)
					}
				}
				co.Array[0] = x
			case OpPop:
				if _, e := pop(); e != nil {
					return NullValue(), e
				}
			case OpDup:
				if len(stack) == 0 {
					return NullValue(), fmt.Errorf("VM stack underflow")
				}
				push(stack[len(stack)-1])
			case OpUnary:
				x, e := pop()
				if e != nil {
					return NullValue(), e
				}
				var z TJValue
				switch in.S {
				case numericMapKeyCast:
					if x.Tag != ValueInt {
						return NullValue(), diag(in.P, "invalid checked integer map key")
					}
					z = FloatValue(float64(x.I))
				case "-":
					if fixedVMWidth(x.Tag) > 0 {
						z = fixedVMValue(x.Tag, 0-uint64(x.I))
					} else if x.Tag == ValueInt {
						z = IntValue(-x.I)
					} else if x.Tag == ValueFloat {
						z = FloatValue(-x.F)
					} else {
						return NullValue(), diag(in.P, "operator - requires a number")
					}
				case "~":
					if fixedVMWidth(x.Tag) > 0 {
						z = fixedVMValue(x.Tag, ^uint64(x.I))
						break
					}
					if x.Tag != ValueInt {
						return NullValue(), diag(in.P, "operator ~ requires int")
					}
					z = IntValue(^x.I)
				case "!":
					if x.Tag != ValueBool {
						return NullValue(), diag(in.P, "operator ! requires bool")
					}
					z = BoolValue(!x.B)
				default:
					return NullValue(), diag(in.P, "unknown unary operator %s", in.S)
				}
				push(z)
			case OpBinary:
				b, e := pop()
				if e != nil {
					return NullValue(), e
				}
				a, e := pop()
				if e != nil {
					return NullValue(), e
				}
				z, e := applyTJBinary(in.S, a, b, v.memory)
				if e != nil {
					if signal, ok := e.(vmSignal); ok {
						return NullValue(), signal
					}
					return NullValue(), diag(in.P, "%v", e)
				}
				push(z)
			case OpCall:
				args := make([]TJValue, in.A)
				for i := in.A - 1; i >= 0; i-- {
					x, e := pop()
					if e != nil {
						return NullValue(), e
					}
					args[i] = x
				}
				fiber.calls = append(fiber.calls, args)
				z, e := v.call(in.S, args, in.P)
				fiber.calls = fiber.calls[:len(fiber.calls)-1]
				if e != nil {
					return NullValue(), e
				}
				push(z)
			case OpMakeArray:
				a := make([]TJValue, in.A)
				for i := in.A - 1; i >= 0; i-- {
					x, e := pop()
					if e != nil {
						return NullValue(), e
					}
					a[i] = x
				}
				z := v.memory.NewArray(a)
				push(z)
			case OpMakeMap:
				a := make([]TJMapEntry, in.A)
				for i := in.A - 1; i >= 0; i-- {
					val, e := pop()
					if e != nil {
						return NullValue(), e
					}
					key, e := pop()
					if e != nil {
						return NullValue(), e
					}
					a[i] = TJMapEntry{key, val}
				}
				z := v.memory.NewMap(a)
				push(z)
			case OpMakeStruct:
				f := map[string]TJValue{}
				for i := len(in.Names) - 1; i >= 0; i-- {
					x, e := pop()
					if e != nil {
						return NullValue(), e
					}
					f[in.Names[i]] = x
				}
				decl, ok := v.structs[in.S]
				if !ok {
					return NullValue(), diag(in.P, "unknown struct type '%s'", in.S)
				}
				for n, t := range decl {
					x, ok := f[n]
					if !ok {
						return NullValue(), diag(in.P, "missing field '%s' in %s literal", n, in.S)
					}
					if e := checkTJValueType(v.memory, x, t); e != nil {
						return NullValue(), diag(in.P, "field %s.%s: %v", in.S, n, e)
					}
				}
				push(v.memory.NewStruct(in.S, f))
			case OpIndex:
				k, e := pop()
				if e != nil {
					return NullValue(), e
				}
				o, e := pop()
				if e != nil {
					return NullValue(), e
				}
				if o.Tag == ValueBytes {
					s, _ := v.memory.String(o.S)
					if k.Tag != ValueInt || k.I < 0 || k.I >= int64(len(s)) {
						return NullValue(), diag(in.P, "bytes index out of range")
					}
					push(IntValue(int64(s[k.I])))
				} else if o.Tag == ValueString {
					if k.Tag != ValueInt {
						return NullValue(), diag(in.P, "string index must be int")
					}
					s, _ := v.memory.String(o.S)
					r := []rune(s)
					if k.I < 0 || k.I >= int64(len(r)) {
						return NullValue(), diag(in.P, "string index out of range")
					}
					push(v.memory.StringValue(string(r[k.I])))
				} else {
					x, ok := v.memory.GetIndex(o, k)
					if !ok {
						if obj, exists := v.memory.Object(o); exists {
							switch obj.Kind {
							case ObjectArray:
								return NullValue(), diag(in.P, "array index out of range")
							case ObjectMap:
								return NullValue(), diag(in.P, "map key does not exist")
							case ObjectBytearray:
								return NullValue(), diag(in.P, "bytes index out of range")
							}
						}
						return NullValue(), diag(in.P, "invalid index type")
					}
					push(x)
				}
			case OpField:
				o, e := pop()
				if e != nil {
					return NullValue(), e
				}
				ob, ok := v.memory.Object(o)
				if !ok || ob.Kind != ObjectStruct {
					return NullValue(), diag(in.P, "field access requires a struct")
				}
				x, ok := ob.Fields[in.S]
				if !ok {
					return NullValue(), diag(in.P, "struct has no field '%s'", in.S)
				}
				push(x)
			case OpSetIndex:
				x, e := pop()
				if e != nil {
					return NullValue(), e
				}
				k, e := pop()
				if e != nil {
					return NullValue(), e
				}
				o, e := pop()
				if e != nil {
					return NullValue(), e
				}
				if in.Text != "" {
					old, ok := v.memory.GetIndex(o, k)
					if !ok {
						if obj, exists := v.memory.Object(o); exists {
							switch obj.Kind {
							case ObjectArray:
								return NullValue(), diag(in.P, "array index out of range")
							case ObjectMap:
								return NullValue(), diag(in.P, "map key does not exist")
							case ObjectBytearray:
								return NullValue(), diag(in.P, "bytes index out of range")
							}
						}
						return NullValue(), diag(in.P, "invalid index type")
					}
					x, e = applyTJBinary(in.Text, old, x, v.memory)
					if e != nil {
						if signal, ok := e.(vmSignal); ok {
							return NullValue(), signal
						}
						return NullValue(), diag(in.P, "%v", e)
					}
				}
				if e = v.memory.SetIndex(o, k, x); e != nil {
					return NullValue(), diag(in.P, "%v", e)
				}
			case OpSetField:
				x, e := pop()
				if e != nil {
					return NullValue(), e
				}
				o, e := pop()
				if e != nil {
					return NullValue(), e
				}
				if in.Text != "" {
					ob, ok := v.memory.Object(o)
					if !ok || ob.Kind != ObjectStruct {
						return NullValue(), diag(in.P, "field access requires a struct")
					}
					old, ok := ob.Fields[in.S]
					if !ok {
						return NullValue(), diag(in.P, "struct has no field '%s'", in.S)
					}
					x, e = applyTJBinary(in.Text, old, x, v.memory)
					if e != nil {
						if signal, ok := e.(vmSignal); ok {
							return NullValue(), signal
						}
						return NullValue(), diag(in.P, "%v", e)
					}
				}
				if e = v.memory.SetField(o, in.S, x); e != nil {
					return NullValue(), diag(in.P, "%v", e)
				}
			case OpJump:
				for n := 0; n < in.B; n++ {
					fo, ok := v.memory.Object(frame)
					if !ok || fo.Parent.Tag != ValueObject {
						return NullValue(), diag(in.P, "invalid scope unwind")
					}
					frame = fo.Parent
					fiber.frames[len(fiber.frames)-1] = frame
				}
				if in.A < 0 || in.A > len(code) {
					return NullValue(), diag(in.P, "invalid jump target %d", in.A)
				}
				ip = in.A
			case OpJumpTrue, OpJumpFalse:
				x, e := pop()
				if e != nil {
					return NullValue(), e
				}
				if x.Tag != ValueBool {
					return NullValue(), diag(in.P, "conditional jump requires bool")
				}
				if (in.Op == OpJumpTrue && x.B) || (in.Op == OpJumpFalse && !x.B) {
					ip = in.A
				}
			case OpEnterScope:
				frame = v.memory.NewFrame(frame)
				fiber.frames[len(fiber.frames)-1] = frame
			case OpLeaveScope:
				fo, ok := v.memory.Object(frame)
				if ok && fo.Parent.Tag == ValueObject {
					frame = fo.Parent
					fiber.frames[len(fiber.frames)-1] = frame
				}
			case OpTry:
				handlers = append(handlers, handler{ip, in.B, in.A, len(stack), frame})
			case OpEndTry:
				if len(handlers) == 0 {
					return NullValue(), fmt.Errorf("invalid exception handler stack")
				}
				handlers = handlers[:len(handlers)-1]
			case OpThrow:
				x, e := pop()
				if e != nil {
					return NullValue(), e
				}
				return NullValue(), vmSignal{k: "throw", v: x}
			case OpReturn:
				if len(stack) == 0 {
					return NullValue(), vmSignal{k: "return"}
				}
				x, _ := pop()
				return x, vmSignal{k: "return", v: x}
			case OpBreak:
				return NullValue(), vmSignal{k: "break"}
			case OpContinue:
				return NullValue(), vmSignal{k: "continue"}
			default:
				return NullValue(), diag(in.P, "invalid TJ opcode %d", in.Op)
			}
		}
		return NullValue(), nil
	}
	for {
		result, e := execute()
		if e == nil || len(handlers) == 0 {
			return result, e
		}
		sig, explicit := e.(vmSignal)
		if explicit && sig.k != "throw" {
			return result, e
		}
		h := handlers[len(handlers)-1]
		handlers = handlers[:len(handlers)-1]
		if h.stackDepth > len(stack) {
			return NullValue(), fmt.Errorf("invalid exception stack unwind")
		}
		stack = stack[:h.stackDepth]
		fiber.stacks[len(fiber.stacks)-1] = stack
		frame = h.frame
		fiber.frames[len(fiber.frames)-1] = frame
		ip = h.target
		if explicit {
			push(sig.v)
		} else {
			message := e.Error()
			if strings.HasPrefix(message, "TJ:") {
				if k := strings.Index(message, ": "); k >= 0 {
					message = message[k+2:]
				}
			}
			push(v.memory.StringValue(message))
		}
	}
}
func (v *VM) call(name string, args []TJValue, p Pos) (TJValue, error) {
	if fixedSource(name) || name == "int" || name == "int64" {
		return fixedVMConvert(name, args, p)
	}
	switch name {
	case "compilerPublishArtifact":
		if len(args) != 3 || args[0].Tag != ValueString || args[1].Tag != ValueString || args[2].Tag != ValueBool {
			return BoolValue(false), nil
		}
		source, _ := v.memory.String(args[0].S)
		dest, _ := v.memory.String(args[1].S)
		mode := os.FileMode(0644)
		if args[2].B {
			mode = 0755
		}
		return BoolValue(PublishArtifact(source, dest, mode) == nil), nil
	case "compilerTrustedAsset":
		if len(args) != 2 || args[0].Tag != ValueString || args[1].Tag != ValueString {
			return BoolValue(false), nil
		}
		root, _ := v.memory.String(args[0].S)
		relative, _ := v.memory.String(args[1].S)
		return BoolValue(trustedInstallationFile(root, relative) != ""), nil
	case "compilerPackedRootGraph", "compilerPackedGraphScan", "compilerPackedGraphRoots":
		return IntValue(3), nil // independent TJ reference traversal
	case "compilerBuildTempDir":
		if len(args) != 0 {
			return NullValue(), diag(p, "compilerBuildTempDir expects no arguments")
		}
		if v.buildTempDir == "" {
			base := os.TempDir()
			if filepath.IsAbs(base) {
				if root, err := filepath.EvalSymlinks(base); err == nil {
					v.buildTempDir, _ = os.MkdirTemp(root, "tj-build.")
				}
			}
		}
		return v.memory.StringValue(v.buildTempDir), nil
	case "compilerModuleGlobalInit", "compilerModuleGlobalRead", "compilerModuleGlobalWrite":
		fail := func(message string) (TJValue, error) {
			return NullValue(), vmSignal{k: "throw", v: v.memory.StringValue(message)}
		}
		arity := 2
		if name == "compilerModuleGlobalRead" {
			arity = 1
		}
		if len(args) != arity || args[0].Tag != ValueInt || args[0].I < 0 || args[0].I >= 1<<20 {
			return fail("invalid module global slot")
		}
		slot := args[0].I
		value, exists := v.moduleGlobals[slot]
		if name == "compilerModuleGlobalRead" {
			if !exists {
				return fail("module global not initialized")
			}
			return value, nil
		}
		if name == "compilerModuleGlobalInit" && exists {
			return fail("module global already initialized")
		}
		if name == "compilerModuleGlobalWrite" && !exists {
			return fail("module global not initialized")
		}
		if v.moduleGlobals == nil {
			v.moduleGlobals = make(map[int64]TJValue)
		}
		v.moduleGlobals[slot] = args[1]
		return BoolValue(true), nil
	case "secureRandom":
		if len(args) != 1 || args[0].Tag != ValueInt || args[0].I < 1 || args[0].I > 256 {
			return NullValue(), vmSignal{k: "throw", v: v.memory.StringValue("invalid secure random size")}
		}
		data := make([]byte, int(args[0].I))
		if _, err := rand.Read(data); err != nil {
			return NullValue(), vmSignal{k: "throw", v: v.memory.StringValue("secure random failed")}
		}
		return v.memory.BytesValue(string(data)), nil
	case "gzipNativeAvailable", "gzipNativeEncode", "privateFileRead", "privateFileReplace", "tlsNativeContextCreate", "tlsNativeContextOpen", "tlsNativeContextClose", "tlsNativeResumed", "tlsNativeAvailable", "tlsNativeOpen", "tlsNativeHandshake", "tlsNativeWrite", "tlsNativeRead", "tlsNativeClose", "tcpListenLocal", "tcpAcceptReady", "tcpLocalPort", "mathNativeUnary", "mathNativeBinary", "mathNativeFma", "mathNativePredicate", "mathNativeRound", "mathNativeLdexp", "mathNativeInteger", "mathNativeFsum":
		return NullValue(), diag(p, "%s requires the native compiler", name)
	}
	// Exact dynamic tag checks: no numeric, string or aggregate coercion.
	switch name {
	case "isType", "asType":
		if len(args) != 2 || args[1].Tag != ValueString {
			return NullValue(), diag(p, "concrete type required")
		}
		typ, _ := v.memory.String(args[1].S)
		x := args[0]
		match := false
		switch typ {
		case "int", "int64":
			match = x.Tag == ValueInt
		case "Task":
			match = x.Tag == ValueTask
		case "Error":
			o, ok := v.memory.Object(x)
			match = ok && o.Kind == ObjectError
		case "float", "float64":
			match = x.Tag == ValueFloat
		case "bool":
			match = x.Tag == ValueBool
		case "string":
			match = x.Tag == ValueString
		case "bytes":
			match = x.Tag == ValueBytes
		case "bytearray":
			o, ok := v.memory.Object(x)
			match = ok && o.Kind == ObjectBytearray
		default:
			o, ok := v.memory.Object(x)
			match = ok && o.Kind == ObjectStruct && o.TypeName == typ
		}
		if name == "isType" {
			return BoolValue(match), nil
		}
		if !match {
			return NullValue(), diag(p, "dynamic type mismatch")
		}
		return x, nil
	case "isInt", "asInt", "isFloat", "asFloat", "isBool", "asBool", "isString", "asString", "isBytes", "isBytearray":
		if len(args) != 1 {
			return NullValue(), diag(p, "expected one value")
		}
		x := args[0]
		suffix := name[2:]
		match := false
		switch suffix {
		case "Int":
			match = x.Tag == ValueInt
		case "Float":
			match = x.Tag == ValueFloat
		case "Bool":
			match = x.Tag == ValueBool
		case "String":
			match = x.Tag == ValueString
		case "Bytes":
			match = x.Tag == ValueBytes
		case "Bytearray":
			o, ok := v.memory.Object(x)
			match = ok && o.Kind == ObjectBytearray
		}
		if strings.HasPrefix(name, "is") {
			return BoolValue(match), nil
		}
		if !match {
			if name == "asInt" {
				return vmRuntimeError(v.memory, "TypeMismatch", "expected int in any")
			}
			return NullValue(), diag(p, "expected %s in any", strings.ToLower(suffix))
		}
		return x, nil
	case "sequenceLen":
		if len(args) != 1 {
			return NullValue(), diag(p, "sequence required")
		}
		x := args[0]
		o, ok := v.memory.Object(x)
		if x.Tag != ValueString && x.Tag != ValueBytes && !(ok && (o.Kind == ObjectArray || o.Kind == ObjectBytearray)) {
			return NullValue(), diag(p, "sequence required")
		}
		return v.call("len", args, p)
	}
	// Reject truncation before calling a C-string-equivalent external API.
	var external []int
	switch name {
	case "getEnv", "canonicalPath", "fileExists", "readFile", "writeFile", "readBytes", "writeBytes", "readFileHex", "readFileHexAt", "readFileBytesAt", "writeFileBytesAt", "makeDirs", "bytesFromHex", "hexToText", "sha1Hex", "tcpConnect", "tcpConnectStart", "tcpConnectTimeout", "httpsGetHex", "input", "runProcess":
		external = []int{0}
	case "httpsGetHexWithAgent", "httpsGetRaw":
		external = []int{0, 1}
	case "tcpSendHex":
		external = []int{1}
	case "udpExchangeHex":
		external = []int{0, 2}
	case "netJobStart":
		external = []int{1, 3}
	case "httpSeedPiece", "httpSeedBatch", "httpSeedBatchStart":
		external = []int{0, 1, 5}
	case "writeFileHex":
		external = []int{0, 1}
	case "writeFileHexAt":
		external = []int{0, 2}
	}
	for _, j := range external {
		if j < len(args) && args[j].Tag == ValueString {
			x, _ := v.memory.String(args[j].S)
			if strings.ContainsRune(x, 0) {
				if name == "writeBytes" {
					return vmRuntimeError(v.memory, "InvalidArgument", "embedded NUL in external text argument")
				}
				return NullValue(), diag(p, "embedded NUL in external text argument")
			}
		}
	}

	if name == "getEnv" {
		if len(args) != 1 || args[0].Tag != ValueString {
			return NullValue(), diag(p, "getEnv expects one string")
		}
		key, _ := v.memory.String(args[0].S)
		return v.memory.StringValue(os.Getenv(key)), nil
	}

	if name == "iterationSequence" {
		if len(args) != 1 {
			return NullValue(), diag(p, "iterationSequence expects one value")
		}
		x := args[0]
		o, ok := v.memory.Object(x)
		if ok && o.Kind == ObjectMap {
			return v.call("mapKeys", args, p)
		}
		if x.Tag == ValueString {
			s, _ := v.memory.String(x.S)
			chars := make([]TJValue, 0, len(s))
			for _, ch := range s {
				chars = append(chars, v.memory.StringValue(string(ch)))
			}
			return v.memory.NewArray(chars), nil
		}
		if x.Tag == ValueBytes || (ok && (o.Kind == ObjectArray || o.Kind == ObjectBytearray)) {
			return x, nil
		}
		return NullValue(), diag(p, "iteration requires a map or sequence")
	}
	if name == "mapKeys" {
		if len(args) != 1 {
			return NullValue(), diag(p, "mapKeys expects one map")
		}
		ob, ok := v.memory.Object(args[0])
		if !ok || ob.Kind != ObjectMap {
			return NullValue(), diag(p, "mapKeys requires a map")
		}
		keys := make([]TJValue, len(ob.Entries))
		for i, entry := range ob.Entries {
			keys[i] = entry.Key
		}
		return v.memory.NewArray(keys), nil
	}
	if name == "mapGet" || name == "mapHas" {
		n := 2
		if name == "mapGet" {
			n = 3
		}
		if len(args) != n {
			return NullValue(), diag(p, "invalid map argument count")
		}
		ob, ok := v.memory.Object(args[0])
		if !ok || ob.Kind != ObjectMap {
			return NullValue(), diag(p, "map required")
		}
		val, found := v.memory.GetIndex(args[0], args[1])
		if name == "mapHas" {
			return BoolValue(found), nil
		}
		if found {
			return val, nil
		}
		return args[2], nil
	}

	if name == "mapInt" {
		if len(args) != 2 || args[1].Tag != ValueString {
			return vmRuntimeError(v.memory, "TypeMismatch", "mapInt requires a string-keyed map")
		}
		mapping, valid := v.memory.Object(args[0])
		if !valid || mapping.Kind != ObjectMap {
			return vmRuntimeError(v.memory, "TypeMismatch", "mapInt requires a string-keyed map")
		}
		value, ok := v.memory.GetIndex(args[0], args[1])
		if !ok {
			return vmRuntimeError(v.memory, "MissingKey", "mapInt key does not exist")
		}
		if value.Tag == ValueInt {
			return value, nil
		}
		if value.Tag == ValueString {
			raw, _ := v.memory.String(value.S)
			n, err := checkedDecimal(raw)
			if err == nil {
				return IntValue(n), nil
			}
			if err == strconv.ErrRange {
				return vmRuntimeError(v.memory, "IntegerRange", "mapInt decimal out of range")
			}
		}
		return vmRuntimeError(v.memory, "InvalidInteger", "mapInt value is not an integer")
	}

	if name == "compilerStringByteLen" || name == "compilerStringByteAt" {
		bad := func() (TJValue, error) { return NullValue(), diag(p, "string byte index out of range") }
		if len(args) == 0 || args[0].Tag != ValueString {
			return bad()
		}
		s, ok := v.memory.String(args[0].S)
		if !ok {
			return bad()
		}
		if name == "compilerStringByteLen" && len(args) == 1 {
			return IntValue(int64(len(s))), nil
		}
		if len(args) != 2 || args[1].Tag != ValueInt || args[1].I < 0 || args[1].I >= int64(len(s)) {
			return bad()
		}
		return IntValue(int64(s[args[1].I])), nil
	}
	if strings.HasPrefix(name, "compilerPacked") {
		bad := func() (TJValue, error) { return NullValue(), diag(p, "invalid compiler packed column operation") }
		if len(args) == 0 {
			return bad()
		}
		if name == "compilerPackedSeal" && len(args) == 1 {
			if o, ok := v.memory.Object(args[0]); ok && o.Kind == ObjectArray {
				if len(o.Array) > 64*1024*1024/4 {
					return bad()
				}
				packed := make([]byte, len(o.Array)*4)
				for i, item := range o.Array {
					if item.Tag != ValueInt || item.I < 0 || uint64(item.I) > uint64(^uint32(0)) {
						return bad()
					}
					binary.LittleEndian.PutUint32(packed[i*4:], uint32(item.I))
				}
				return v.memory.BytesValue(string(packed)), nil
			}
		}
		b, ok := v.memory.BinaryData(args[0])
		if name == "compilerPackedSpanGet" {
			if len(args) != 4 || args[1].Tag != ValueInt || args[2].Tag != ValueInt || args[3].Tag != ValueInt {
				return bad()
			}
			start, count, index := args[1].I, args[2].I, args[3].I
			n := int64(len(b) / 4)
			if !ok || len(b)%4 != 0 || start < 0 || start > n || count < 0 || count > n-start || index < 0 || index >= count {
				return IntValue(int64(^uint32(0))), nil
			}
			return IntValue(int64(binary.LittleEndian.Uint32(b[int(start+index)*4:]))), nil
		}
		if name == "compilerPackedValidateRows" && (!ok || len(b)%4 != 0) {
			if len(args) != 3 || args[2].Tag != ValueInt || args[2].I < 0 || args[2].I > 64*1024*1024/4 {
				return bad()
			}
			return IntValue(1), nil
		}
		if name == "compilerPackedRemap" {
			if len(args) != 5 || args[3].Tag != ValueInt || args[4].Tag != ValueInt {
				return bad()
			}
			dst, valid := v.memory.Object(args[0])
			mobj, _ := v.memory.Object(args[2])
			src, sok := v.memory.BinaryData(args[1])
			mapping, mok := v.memory.BinaryData(args[2])
			start, count := args[3].I, args[4].I
			missing := IntValue(int64(^uint32(0)))
			if !ok || len(b)%4 != 0 || !valid || dst.Kind != ObjectBytearray || dst == mobj || !sok || !mok || len(src)%4 != 0 || len(mapping)%4 != 0 || start < 0 || count < 0 || start > int64(len(src)/4) || count > int64(len(src)/4)-start || count > int64((64*1024*1024-len(b))/4) {
				return missing, nil
			}
			for i := int64(0); i < count; i++ {
				id := uint64(binary.LittleEndian.Uint32(src[(start+i)*4:]))
				if id >= uint64(len(mapping)/4) || binary.LittleEndian.Uint32(mapping[id*4:]) == 0 {
					return missing, nil
				}
			}
			at := len(b) / 4
			for i := int64(0); i < count; i++ {
				id := uint64(binary.LittleEndian.Uint32(src[(start+i)*4:]))
				dst.Binary = binary.LittleEndian.AppendUint32(dst.Binary, binary.LittleEndian.Uint32(mapping[id*4:])-1)
			}
			return IntValue(int64(at)), nil
		}
		if name == "compilerPackedCFG" {
			if len(args) != 5 {
				return bad()
			}
			return IntValue(3), nil // native scratch operation unavailable in VM; use TJ reference CFG
		}
		if name == "compilerPackedDefAt" {
			if len(args) != 6 || args[3].Tag != ValueInt || args[4].Tag != ValueInt || args[5].Tag != ValueInt {
				return bad()
			}
			types, tok := v.memory.BinaryData(args[1])
			intervals, iok := v.memory.BinaryData(args[2])
			id, block, index := args[3].I, args[4].I, args[5].I
			if !ok || !tok || !iok || len(b)%8 != 0 || len(types)%4 != 0 || len(intervals)%8 != 0 || id < 0 || id >= int64(len(b)/8) || id >= int64(len(types)/4) || block < 0 || block >= int64(len(intervals)/8) || index < 0 {
				return IntValue(0), nil
			}
			def := binary.LittleEndian.Uint32(b[id*8:])
			typ := binary.LittleEndian.Uint32(types[id*4:])
			if def == 0 || typ == 0 || typ == ^uint32(0) {
				return IntValue(0), nil
			}
			if def == 1 {
				return IntValue(int64(^uint32(0))), nil
			}
			db, pos := int64(def-2), binary.LittleEndian.Uint32(b[id*8+4:])
			if db >= int64(len(intervals)/8) || pos == 0 {
				return IntValue(0), nil
			}
			if db == block {
				if int64(pos-1) < index {
					return IntValue(int64(typ)), nil
				}
				return IntValue(0), nil
			}
			if binary.LittleEndian.Uint32(intervals[db*8:]) <= binary.LittleEndian.Uint32(intervals[block*8:]) && binary.LittleEndian.Uint32(intervals[block*8+4:]) <= binary.LittleEndian.Uint32(intervals[db*8+4:]) {
				return IntValue(int64(typ)), nil
			}
			return IntValue(0), nil
		}
		if name == "compilerPackedIndexBlock" {
			if len(args) != 4 || args[3].Tag != ValueInt {
				return bad()
			}
			dst, valid := v.memory.Object(args[2])
			src, _ := v.memory.Object(args[0])
			handlesObj, _ := v.memory.Object(args[1])
			if !valid || dst.Kind != ObjectBytearray || dst == src || dst == handlesObj {
				return IntValue(2), nil
			}
			handles, hok := v.memory.BinaryData(args[1])
			block := args[3].I
			if !ok || len(b)%28 != 0 || !hok || len(handles)%4 != 0 || len(dst.Binary)%8 != 0 || block < 0 || block > int64(^uint32(0))-2 {
				return IntValue(1), nil
			}
			for i := 0; i < len(handles)/4; i++ {
				row := uint64(binary.LittleEndian.Uint32(handles[i*4:]))
				if row >= uint64(len(b)/28) {
					return IntValue(1), nil
				}
				id := uint64(binary.LittleEndian.Uint32(b[row*28:]))
				if id > 2147483647 || id >= uint64(len(dst.Binary)/8) {
					return IntValue(1), nil
				}
				at := id * 8
				if binary.LittleEndian.Uint32(dst.Binary[at:]) != 0 {
					return IntValue(1), nil
				}
				binary.LittleEndian.PutUint32(dst.Binary[at:], uint32(block)+2)
				binary.LittleEndian.PutUint32(dst.Binary[at+4:], uint32(i)+1)
			}
			return IntValue(0), nil
		}
		if !ok || len(b)%4 != 0 {
			return bad()
		}
		u32 := func(i int) (uint32, bool) {
			if i >= len(args) || args[i].Tag != ValueInt || args[i].I < 0 || uint64(args[i].I) > uint64(^uint32(0)) {
				return 0, false
			}
			return uint32(args[i].I), true
		}
		switch name {
		case "compilerPackedFill":
			o, ok := v.memory.Object(args[0])
			count, valid := u32(1)
			value, validValue := u32(2)
			if !ok || o.Kind != ObjectBytearray || len(args) != 3 || !valid || !validValue || uint64(count) > uint64((64*1024*1024-len(b))/4) {
				return bad()
			}
			at := len(b) / 4
			o.Binary = append(o.Binary, make([]byte, int(count)*4)...)
			for i := at; i < at+int(count); i++ {
				binary.LittleEndian.PutUint32(o.Binary[i*4:], value)
			}
			return IntValue(int64(at)), nil
		case "compilerPackedRetire":
			o, ok := v.memory.Object(args[0])
			keep, valid := u32(1)
			if !ok || o.Kind != ObjectBytearray || len(args) != 2 || !valid || keep > 64*1024*1024 {
				return bad()
			}
			if cap(o.Binary) > int(keep) {
				o.Binary = nil
			} else {
				o.Binary = o.Binary[:0]
			}
			return BoolValue(true), nil
		case "compilerPackedAppendRow":
			o, ok := v.memory.Object(args[0])
			if !ok || o.Kind != ObjectBytearray || len(args) != 8 || len(b)%28 != 0 || len(b) > 64*1024*1024-28 {
				return bad()
			}
			var words [7]uint32
			for i := 0; i < 7; i++ {
				a := args[i+1]
				if a.Tag != ValueInt || (i == 0 || i == 2) && (a.I < -2147483648 || a.I > 2147483647) || (i != 0 && i != 2) && (a.I < 0 || a.I > 4294967295) {
					return bad()
				}
				words[i] = uint32(a.I)
			}
			row := len(b) / 28
			for _, w := range words {
				o.Binary = binary.LittleEndian.AppendUint32(o.Binary, w)
			}
			return IntValue(int64(row)), nil
		case "compilerPackedCopy":
			o, ok := v.memory.Object(args[0])
			if !ok || o.Kind != ObjectBytearray || len(args) != 4 || args[2].Tag != ValueInt || args[3].Tag != ValueInt {
				return bad()
			}
			start, n := args[2].I, args[3].I
			if arr, found := v.memory.Object(args[1]); found && arr.Kind == ObjectArray {
				if start < 0 || n < 0 || start > int64(len(arr.Array)) || n > int64(len(arr.Array))-start {
					return IntValue(4294967295), nil
				}
				for _, x := range arr.Array[start : start+n] {
					if x.Tag != ValueInt || x.I < 0 || x.I > 4294967295 {
						return IntValue(4294967295), nil
					}
				}
				if n == 0 {
					return IntValue(0), nil
				}
				if n > int64((64*1024*1024-len(b))/4) {
					return bad()
				}
				at := len(b) / 4
				for _, x := range arr.Array[start : start+n] {
					o.Binary = binary.LittleEndian.AppendUint32(o.Binary, uint32(x.I))
				}
				return IntValue(int64(at)), nil
			}
			src, ok := v.memory.BinaryData(args[1])
			if !ok || len(src)%4 != 0 || start < 0 || n < 0 || start > int64(len(src)/4) || n > int64(len(src)/4)-start {
				return IntValue(4294967295), nil
			}
			if n == 0 {
				return IntValue(0), nil
			}
			if n > int64((64*1024*1024-len(b))/4) {
				return bad()
			}
			at := len(b) / 4
			o.Binary = append(o.Binary, src[start*4:(start+n)*4]...)
			return IntValue(int64(at)), nil
		case "compilerPackedRowField", "compilerPackedOperand":
			operand := name == "compilerPackedOperand"
			ri, fi := 1, 2
			if operand {
				ri, fi = 2, 4
			}
			if len(args) != fi+1 {
				return bad()
			}
			row, ok := u32(ri)
			field, valid := u32(fi)
			if !ok || !valid || len(b)%28 != 0 || uint64(row) >= uint64(len(b)/28) || field >= 7 {
				return bad()
			}
			off := int(row)*28 + int(field)*4
			word := binary.LittleEndian.Uint32(b[off:])
			if !operand {
				if field == 0 || field == 2 {
					return IntValue(int64(int32(word))), nil
				}
				return IntValue(int64(word)), nil
			}
			if field != 3 && field != 5 || args[3].Tag != ValueInt {
				return bad()
			}
			index := args[3].I
			count := binary.LittleEndian.Uint32(b[off+4:])
			if index < 0 || uint64(index) >= uint64(count) {
				return IntValue(4294967295), nil
			}
			src, ok := v.memory.BinaryData(args[1])
			at := uint64(word) + uint64(index)
			if !ok || len(src)%4 != 0 || at >= uint64(len(src)/4) {
				return bad()
			}
			return IntValue(int64(binary.LittleEndian.Uint32(src[at*4:]))), nil
		case "compilerPackedGet":
			i, ok := u32(1)
			if len(args) != 2 || !ok || uint64(i) >= uint64(len(b)/4) {
				return bad()
			}
			return IntValue(int64(binary.LittleEndian.Uint32(b[int(i)*4:]))), nil
		case "compilerPackedLen":
			if len(args) != 1 {
				return bad()
			}
			return IntValue(int64(len(b) / 4)), nil
		case "compilerPackedTake":
			if len(args) != 1 {
				return bad()
			}
			if args[0].Tag == ValueBytes {
				return args[0], nil
			}
			o, ok := v.memory.Object(args[0])
			if !ok || o.Kind != ObjectBytearray {
				return bad()
			}
			out := v.memory.BytesValue(string(b))
			o.Binary = nil
			return out, nil
		case "compilerPackedValidateRows":
			if len(args) != 3 || args[2].Tag != ValueInt || args[2].I < 0 || args[2].I > 64*1024*1024/4 {
				return bad()
			}
			handles, ok := v.memory.BinaryData(args[1])
			if !ok || len(handles)%4 != 0 || len(b)%28 != 0 {
				return IntValue(1), nil
			}
			words := uint64(args[2].I)
			for i := 0; i < len(handles); i += 4 {
				row := uint64(binary.LittleEndian.Uint32(handles[i:]))
				if row >= uint64(len(b)/28) {
					return IntValue(1), nil
				}
				at := int(row) * 28
				for _, field := range []int{12, 20} {
					start := uint64(binary.LittleEndian.Uint32(b[at+field:]))
					count := uint64(binary.LittleEndian.Uint32(b[at+field+4:]))
					if start > words || count > words-start {
						return IntValue(2), nil
					}
				}
			}
			return IntValue(0), nil

		case "compilerPackedSeal":
			if len(args) != 1 {
				return bad()
			}
			return v.memory.BytesValue(string(b)), nil
		case "compilerPackedPush", "compilerPackedSet":
			o, ok := v.memory.Object(args[0])
			if !ok || o.Kind != ObjectBytearray {
				return bad()
			}
			if name == "compilerPackedPush" {
				x, ok := u32(1)
				if len(args) != 2 || !ok || len(b) > 64*1024*1024-4 {
					return bad()
				}
				o.Binary = binary.LittleEndian.AppendUint32(o.Binary, x)
			} else {
				i, ok := u32(1)
				x, valid := u32(2)
				if len(args) != 3 || !ok || !valid || uint64(i) >= uint64(len(b)/4) {
					return bad()
				}
				binary.LittleEndian.PutUint32(o.Binary[int(i)*4:], x)
			}
			return BoolValue(true), nil
		default:
			return bad()
		}
	}
	if name == "compilerFormatSpan" {
		bad := func() (TJValue, error) { return NullValue(), diag(p, "invalid compiler text span or template") }
		if len(args) != 5 || args[1].Tag != ValueInt || args[2].Tag != ValueInt || args[3].Tag != ValueString || args[4].Tag != ValueString {
			return bad()
		}
		fields, ok := v.memory.Object(args[0])
		start, stop := args[1].I, args[2].I
		if !ok || fields.Kind != ObjectArray || start < 0 || stop < start || stop > int64(len(fields.Array)) {
			return bad()
		}
		pattern, _ := v.memory.String(args[3].S)
		replacement, _ := v.memory.String(args[4].S)
		var out strings.Builder
		for i := 0; i < len(pattern); i++ {
			c := pattern[i]
			if c != '$' {
				out.WriteByte(c)
				continue
			}
			i++
			if i == len(pattern) {
				return bad()
			}
			c = pattern[i]
			if c == '$' {
				out.WriteByte('$')
				continue
			}
			if c == 'v' {
				out.WriteString(replacement)
				continue
			}
			var field int64
			if c >= '0' && c <= '9' {
				field = int64(c - '0')
			} else if c >= 'a' && c <= 'f' {
				field = int64(c - 'a' + 10)
			} else {
				return bad()
			}
			if field >= stop-start {
				return bad()
			}
			item := fields.Array[start+field]
			if item.Tag != ValueString {
				return bad()
			}
			value, _ := v.memory.String(item.S)
			out.WriteString(value)
		}
		return v.memory.StringValue(out.String()), nil
	}
	if name == "compilerArrayExtend" {
		if len(args) != 2 {
			return NullValue(), diag(p, "invalid compiler array extension")
		}
		dst, ok := v.memory.Object(args[0])
		src, found := v.memory.Object(args[1])
		if !ok || !found || dst.Kind != ObjectArray || src.Kind != ObjectArray || dst.CompilerSealed {
			return NullValue(), diag(p, "invalid compiler array extension")
		}
		dst.Array = append(dst.Array, src.Array...)
		return BoolValue(true), nil
	}
	if name == "compilerArrayTruncate" {
		if len(args) != 2 || args[1].Tag != ValueInt {
			return NullValue(), diag(p, "invalid compiler scope truncation")
		}
		o, ok := v.memory.Object(args[0])
		n := args[1].I
		if !ok || o.Kind != ObjectArray || o.CompilerSealed || n < 0 || n > int64(len(o.Array)) {
			return NullValue(), diag(p, "invalid compiler scope truncation")
		}
		clear(o.Array[int(n):])
		o.Array = o.Array[:int(n)]
		return BoolValue(true), nil
	}
	if name == "compilerFunctionProfile" {
		return BoolValue(false), nil // Native-only profiling.
	}
	if name == "compilerArenaPhase" {
		if len(args) != 1 || args[0].Tag != ValueInt || args[0].I < 0 || args[0].I > 4 {
			return NullValue(), diag(p, "invalid compiler phase")
		}
		return BoolValue(true), nil
	}
	if name == "compilerSealRecord" {
		if len(args) != 1 {
			return NullValue(), diag(p, "compilerSealRecord expects one argument")
		}
		o, ok := v.memory.Object(args[0])
		if !ok || o.Kind != ObjectStruct {
			return NullValue(), diag(p, "compiler record sealing requires a serial record")
		}
		o.CompilerSealed = true
		return BoolValue(true), nil
	}
	if name == "compilerSealGraph" {
		if len(args) != 1 {
			return NullValue(), diag(p, "compilerSealGraph expects one argument")
		}
		v.memory.SealGraph(args[0])
		return BoolValue(true), nil
	}
	if spec, ok := syncBuiltins[name]; ok {
		return v.callSync(name, spec, args, p)
	}
	switch name {
	case "__tj_spawn":
		if len(args) != 2 || args[0].Tag != ValueString {
			return NullValue(), diag(p, "spawn expects named worker")
		}
		worker, _ := v.memory.String(args[0].S)
		f, ok := v.funcs[worker]
		if !ok || len(f.Params) != 1 || f.Ret != "int" {
			return NullValue(), diag(p, "invalid spawn worker")
		}
		if e := checkTJValueType(v.memory, args[1], f.Params[0].Type); e != nil {
			return NullValue(), diag(p, "spawn argument: %v", e)
		}
		if len(v.tasks) >= 64 {
			return NullValue(), diag(p, "task limit reached; join completed tasks")
		}
		if v.tasks == nil {
			v.tasks = make(map[int64]*vmTask)
		}
		v.nextTask++
		v.createTask(v.nextTask, worker, args[1], p)
		return TJValue{Tag: ValueTask, I: v.nextTask}, nil
	case "join":
		if len(args) != 1 || args[0].Tag != ValueTask {
			return NullValue(), diag(p, "invalid task handle")
		}
		if v.currentFiber.id != 0 {
			return NullValue(), diag(p, "task join is main-thread only in this preview")
		}
		task := v.tasks[args[0].I]
		if task == nil {
			return NullValue(), diag(p, "unknown or already joined task")
		}
		if e := v.waitFiber(func() bool { return task.done }, p); e != nil {
			return NullValue(), e
		}
		<-task.fiber.finished
		delete(v.tasks, args[0].I)
		return task.result, task.err
	case "taskYield":
		if len(args) != 0 {
			return NullValue(), diag(p, "taskYield expects no arguments")
		}
		v.yieldFiber()
		return BoolValue(true), nil
	}
	if f, ok := v.funcs[name]; ok {
		if len(args) != len(f.Params) {
			return NullValue(), diag(p, "function '%s' expects %d arguments, got %d", name, len(f.Params), len(args))
		}
		frame := v.memory.NewFrame(v.globals)
		for i, a := range args {
			par := f.Params[i]
			if e := checkTJValueType(v.memory, a, par.Type); e != nil {
				return NullValue(), diag(p, "argument %d ('%s') of %s: %v", i+1, par.Name, name, e)
			}
			fo, _ := v.memory.Object(frame)
			fo.Fields[par.Name] = v.memory.NewCell(a, false, par.Type)
		}
		x, e := v.run(f.Code, frame)
		if sig, ok := e.(vmSignal); ok && sig.k == "return" {
			if f.Ret != "" && f.Ret != "void" {
				if er := checkTJValueType(v.memory, sig.v, f.Ret); er != nil {
					return NullValue(), diag(p, "return from %s: %v", name, er)
				}
			}
			return sig.v, nil
		}
		if e != nil {
			return NullValue(), e
		}
		return x, nil
	}
	if name == "bytearray" {
		n := int64(0)
		if len(args) > 1 {
			return NullValue(), diag(p, "invalid bytearray size")
		}
		if len(args) == 1 {
			if args[0].Tag != ValueInt {
				return NullValue(), diag(p, "invalid bytearray size")
			}
			n = args[0].I
		}
		if n < 0 || n > 64*1024*1024 {
			return NullValue(), diag(p, "invalid bytearray size")
		}
		return v.memory.NewBytearray(int(n)), nil
	}
	if name == "asBytes" || name == "asBytearray" || name == "bytes" {
		if len(args) != 1 {
			return NullValue(), diag(p, "invalid binary cast")
		}
		x := args[0]
		if name == "asBytes" && x.Tag == ValueBytes {
			return x, nil
		}
		if name == "asBytearray" {
			if o, ok := v.memory.Object(x); ok && o.Kind == ObjectBytearray {
				return x, nil
			}
		}
		if name == "bytes" {
			if b, ok := v.memory.BinaryData(x); ok {
				return v.memory.BytesValue(string(b)), nil
			}
		}
		return NullValue(), diag(p, "invalid binary cast")
	}
	if strings.HasPrefix(name, "buffer_") {
		if len(args) == 0 {
			return NullValue(), diag(p, "invalid bytearray operation")
		}
		o, ok := v.memory.Object(args[0])
		if !ok || o.Kind != ObjectBytearray {
			return NullValue(), diag(p, "invalid bytearray operation")
		}
		err := diag(p, "invalid bytearray operation")
		size := func(i int) (int, bool) {
			if i >= len(args) || args[i].Tag != ValueInt || args[i].I < 0 || args[i].I > 64*1024*1024 {
				return 0, false
			}
			return int(args[i].I), true
		}
		switch name {
		case "buffer_length":
			return IntValue(int64(len(o.Binary))), nil
		case "buffer_hex":
			return v.memory.StringValue(hex.EncodeToString(o.Binary)), nil
		case "buffer_freeze":
			return v.memory.BytesValue(string(o.Binary)), nil
		case "buffer_clear":
			o.Binary = o.Binary[:0]
		case "buffer_reserve":
			n, ok := size(1)
			if !ok {
				return NullValue(), err
			}
			if cap(o.Binary) < n {
				b := make([]byte, len(o.Binary), n)
				copy(b, o.Binary)
				o.Binary = b
			}
		case "buffer_append":
			n, ok := size(1)
			if !ok || n > 255 || len(o.Binary) >= 64*1024*1024 {
				return NullValue(), err
			}
			o.Binary = append(o.Binary, byte(n))
		case "buffer_extend":
			if len(args) != 2 {
				return NullValue(), err
			}
			b, ok := v.memory.BinaryData(args[1])
			if !ok || len(b) > 64*1024*1024-len(o.Binary) {
				return NullValue(), err
			}
			o.Binary = append(o.Binary, b...)
		case "buffer_extend_range":
			if len(args) != 4 || args[2].Tag != ValueInt || args[2].I < 0 {
				return NullValue(), err
			}
			b, ok := v.memory.BinaryData(args[1])
			n, ok2 := size(3)
			if !ok || !ok2 || args[2].I > int64(len(b)) || n > len(b)-int(args[2].I) || n > 64*1024*1024-len(o.Binary) {
				return NullValue(), err
			}
			off := int(args[2].I)
			o.Binary = append(o.Binary, b[off:off+n]...)
		case "buffer_writeAt":
			if len(args) != 3 {
				return NullValue(), err
			}
			off, ok := size(1)
			b, ok2 := v.memory.BinaryData(args[2])
			if !ok || !ok2 || off > len(o.Binary) || len(b) > len(o.Binary)-off {
				return NullValue(), err
			}
			copy(o.Binary[off:], b)
		case "buffer_readAt":
			off, ok := size(1)
			n, ok2 := size(2)
			if !ok || !ok2 || off > len(o.Binary) || n > len(o.Binary)-off {
				return NullValue(), err
			}
			return v.memory.BytesValue(string(o.Binary[off : off+n])), nil
		case "buffer_consume":
			n, ok := size(1)
			if !ok || n > len(o.Binary) {
				return NullValue(), err
			}
			copy(o.Binary, o.Binary[n:])
			o.Binary = o.Binary[:len(o.Binary)-n]
		default:
			return NullValue(), err
		}
		return BoolValue(true), nil
	}
	if strings.HasPrefix(name, "__string_") {
		method := strings.TrimPrefix(name, "__string_")
		if len(args) > 0 {
			recv := ""
			if args[0].Tag == ValueBytes {
				recv = "bytes"
			}
			if args[0].Tag == ValueString {
				recv = "string"
			}
			if o, ok := v.memory.Object(args[0]); ok && o.Kind == ObjectBytearray {
				recv = "bytearray"
			}
			if m, ok := lookupBinaryMethod(recv, method); ok {
				if len(args) != len(m.args)+1 {
					return NullValue(), diag(p, "wrong binary method arity")
				}
				if m.builtin != "" {
					return v.call(m.builtin, args, p)
				}
			}
		}
		if len(args) < 1 || args[0].Tag != ValueString {
			return NullValue(), diag(p, "string method receiver must be a string")
		}
		s, _ := v.memory.String(args[0].S)
		arg := ""
		if len(args) > 1 {
			if args[1].Tag != ValueString {
				return NullValue(), diag(p, "string method argument must be a string")
			}
			arg, _ = v.memory.String(args[1].S)
		}
		switch method {
		case "strip":
			return v.memory.StringValue(strings.TrimFunc(s, unicodeIsSpace)), nil
		case "lstrip":
			return v.memory.StringValue(strings.TrimLeftFunc(s, unicodeIsSpace)), nil
		case "rstrip":
			return v.memory.StringValue(strings.TrimRightFunc(s, unicodeIsSpace)), nil
		case "lower", "casefold":
			return v.memory.StringValue(unicodeTransform(s, method)), nil
		case "upper":
			return v.memory.StringValue(unicodeTransform(s, "upper")), nil
		case "capitalize":
			return v.memory.StringValue(unicodeTransform(s, "capitalize")), nil
		case "startswith":
			return BoolValue(strings.HasPrefix(s, arg)), nil
		case "endswith":
			return BoolValue(strings.HasSuffix(s, arg)), nil
		case "count":
			return IntValue(int64(strings.Count(s, arg))), nil
		case "find":
			i := strings.Index(s, arg)
			if i < 0 {
				return IntValue(-1), nil
			}
			return IntValue(int64(utf8.RuneCountInString(s[:i]))), nil
		case "isdigit":
			return BoolValue(s != "" && allRunes(s, unicodeIsDigit)), nil
		case "isalpha":
			return BoolValue(s != "" && allRunes(s, unicodeIsLetter)), nil
		case "isalnum":
			return BoolValue(s != "" && allRunes(s, func(r rune) bool { return unicodeIsLetter(r) || unicodeIsDigit(r) })), nil
		case "isspace":
			return BoolValue(s != "" && allRunes(s, unicodeIsSpace)), nil
		}
	}
	switch name {
	case "toString", "intToString":
		if len(args) != 1 {
			return NullValue(), diag(p, "%s expects one argument", name)
		}
		if name == "intToString" && args[0].Tag != ValueInt {
			return NullValue(), diag(p, "intToString expects int")
		}
		return v.memory.StringValue(v.memory.StringConversion(args[0])), nil
	case "toInt", "parseInt":
		if len(args) != 1 || args[0].Tag != ValueString {
			return NullValue(), diag(p, "%s expects one string", name)
		}
		raw, _ := v.memory.String(args[0].S)
		n, err := checkedDecimal(raw)
		if err == strconv.ErrRange {
			return vmRuntimeError(v.memory, "IntegerRange", "decimal integer out of range")
		}
		if err != nil {
			return vmRuntimeError(v.memory, "InvalidInteger", "invalid decimal integer")
		}
		return IntValue(n), nil
	case "raiseError":
		if len(args) != 2 || args[0].Tag != ValueString || args[1].Tag != ValueString {
			return NullValue(), diag(p, "raiseError expects a code and message")
		}
		return NullValue(), vmSignal{k: "throw", v: v.memory.alloc(&ArenaObject{Kind: ObjectError, Array: args})}
	case "errorCode", "errorMessage":
		if len(args) != 1 {
			return NullValue(), diag(p, "%s expects one Error", name)
		}
		obj, ok := v.memory.Object(args[0])
		if !ok || obj.Kind != ObjectError {
			return vmRuntimeError(v.memory, "TypeMismatch", "expected Error")
		}
		if name == "errorCode" {
			return obj.Array[0], nil
		}
		return obj.Array[1], nil

	case "bytesFind", "bytesStartswith", "bytesEndswith", "bytesCount", "bytesConcat":
		if len(args) != 2 || args[0].Tag != ValueBytes || args[1].Tag != ValueBytes {
			return NullValue(), diag(p, "expected two bytes arguments")
		}
		a, _ := v.memory.String(args[0].S)
		b, _ := v.memory.String(args[1].S)
		switch name {
		case "bytesFind":
			return IntValue(int64(strings.Index(a, b))), nil
		case "bytesStartswith":
			return BoolValue(strings.HasPrefix(a, b)), nil
		case "bytesEndswith":
			return BoolValue(strings.HasSuffix(a, b)), nil
		case "bytesCount":
			if b == "" {
				return IntValue(int64(len(a) + 1)), nil
			}
			return IntValue(int64(strings.Count(a, b))), nil
		default:
			return v.memory.BytesValue(a + b), nil
		}
	case "htmlEscapeAppend":
		if len(args) != 3 || args[1].Tag != ValueString || args[2].Tag != ValueInt ||
			args[2].I < 0 || args[2].I > 64<<20 {
			return NullValue(), diag(p, "invalid bytearray operation")
		}
		buffer, ok := v.memory.Object(args[0])
		if !ok || buffer.Kind != ObjectBytearray {
			return NullValue(), diag(p, "invalid bytearray operation")
		}
		text, _ := v.memory.String(args[1].S)
		if len(text) > 131072 {
			return NullValue(), diag(p, "HTML input limit")
		}
		escaped := strings.NewReplacer("&", "&amp;", "<", "&lt;", ">", "&gt;", "\"",
			"&quot;", "'", "&#39;").Replace(text)
		if len(escaped) > int(args[2].I)-len(buffer.Binary) {
			return BoolValue(false), nil
		}
		buffer.Binary = append(buffer.Binary, escaped...)
		return BoolValue(true), nil
	case "bytesFromHex", "bytesEncode", "bytesHex", "bytesDecode", "bytesSlice", "readBytes", "writeBytes", "hexByteAt":
		if len(args) == 0 {
			return NullValue(), diag(p, "missing binary argument")
		}
		s, _ := v.memory.String(args[0].S)
		switch name {
		case "bytesFromHex":
			b, e := hex.DecodeString(s)
			if e != nil {
				return NullValue(), diag(p, "invalid hexadecimal")
			}
			return v.memory.BytesValue(string(b)), nil
		case "bytesEncode":
			return v.memory.BytesValue(s), nil
		case "bytesHex":
			return v.memory.StringValue(hex.EncodeToString([]byte(s))), nil
		case "bytesDecode":
			return v.memory.StringValue(s), nil
		case "bytesSlice":
			start, n := args[1].I, args[2].I
			if start < 0 || n < 0 || start > int64(len(s)) || n > int64(len(s))-start {
				return NullValue(), diag(p, "bytes slice out of range")
			}
			return v.memory.BytesValue(s[start : start+n]), nil
		case "readBytes":
			b, e := os.ReadFile(s)
			if e != nil {
				return NullValue(), diag(p, "cannot read binary file")
			}
			return v.memory.BytesValue(string(b)), nil
		case "writeBytes":
			b, _ := v.memory.String(args[1].S)
			if err := os.WriteFile(s, []byte(b), 0644); err != nil {
				return vmRuntimeError(v.memory, "IOError", "cannot write binary file")
			}
			return NullValue(), nil
		case "hexByteAt":
			i := args[1].I
			if i < 0 || i >= int64(len(s)) || int64(len(s))-i < 2 {
				return IntValue(-1), nil
			}
			b, e := hex.DecodeString(s[i : i+2])
			if e != nil {
				return IntValue(-1), nil
			}
			return IntValue(int64(b[0])), nil
		}
		return NullValue(), diag(p, "invalid binary operation")
	case "hexToText":
		if len(args) != 1 || args[0].Tag != ValueString {
			return NullValue(), diag(p, "hexToText expects one hex string")
		}
		raw, _ := v.memory.String(args[0].S)
		b, err := hex.DecodeString(raw)
		if err != nil {
			return NullValue(), diag(p, "hexToText expects even-length hexadecimal")
		}
		return v.memory.StringValue(string(b)), nil
	case "readFileHex":
		if len(args) != 1 || args[0].Tag != ValueString {
			return NullValue(), diag(p, "readFileHex expects one path")
		}
		path, _ := v.memory.String(args[0].S)
		data, err := os.ReadFile(path)
		if err != nil {
			return v.memory.StringValue(""), nil
		}
		return v.memory.StringValue(hex.EncodeToString(data)), nil
	case "writeFileHex":
		if len(args) != 2 || args[0].Tag != ValueString || args[1].Tag != ValueString {
			return NullValue(), diag(p, "writeFileHex expects (path, hex)")
		}
		path, _ := v.memory.String(args[0].S)
		raw, _ := v.memory.String(args[1].S)
		data, err := hex.DecodeString(raw)
		if err != nil {
			return BoolValue(false), nil
		}
		return BoolValue(os.WriteFile(path, data, 0644) == nil), nil
	case "monotonicMillis":
		if len(args) != 0 {
			return NullValue(), diag(p, "monotonicMillis expects no arguments")
		}
		return IntValue(time.Since(vmProcessStart).Milliseconds()), nil
	case "compilerStartWorkers":
		if len(args) != 1 {
			return NullValue(), diag(p, "compilerStartWorkers expects one integer")
		}
		return IntValue(1), nil
	case "compilerGCProfile", "compilerEpoch":
		if len(args) != 0 {
			return NullValue(), diag(p, "compilerGCProfile expects no arguments")
		}
		return BoolValue(true), nil
	case "unixSeconds":
		if len(args) != 0 {
			return NullValue(), diag(p, "unixSeconds expects no arguments")
		}
		return IntValue(time.Now().Unix()), nil
	case "readFileBytesAt":
		if len(args) != 3 || args[0].Tag != ValueString || args[1].Tag != ValueInt || args[2].Tag != ValueInt {
			return NullValue(), diag(p, "readFileBytesAt expects (string, int, int)")
		}
		path, _ := v.memory.String(args[0].S)
		offset, n := args[1].I, args[2].I
		if offset < 0 || n < 1 || n > 64*1024*1024 {
			return v.memory.BytesValue(""), nil
		}
		f, err := os.Open(path)
		if err != nil {
			return v.memory.BytesValue(""), nil
		}
		defer f.Close()
		data := make([]byte, int(n))
		got, err := f.ReadAt(data, offset)
		if err != nil || got != len(data) {
			return v.memory.BytesValue(""), nil
		}
		return v.memory.BytesValue(string(data)), nil
	case "readFileHexAt":
		if len(args) != 3 || args[0].Tag != ValueString || args[1].Tag != ValueInt || args[2].Tag != ValueInt {
			return NullValue(), diag(p, "readFileHexAt expects (string, int, int)")
		}
		path, _ := v.memory.String(args[0].S)
		offset, n := args[1].I, args[2].I
		if offset < 0 || n < 1 || n > 64*1024*1024 {
			return v.memory.StringValue(""), nil
		}
		f, err := os.Open(path)
		if err != nil {
			return v.memory.StringValue(""), nil
		}
		defer f.Close()
		data := make([]byte, int(n))
		got, err := f.ReadAt(data, offset)
		if err != nil || got != len(data) {
			return v.memory.StringValue(""), nil
		}
		return v.memory.StringValue(hex.EncodeToString(data)), nil
	case "writeFileBytesAt":
		if len(args) != 4 || args[0].Tag != ValueString || args[1].Tag != ValueInt || args[3].Tag != ValueInt {
			return NullValue(), diag(p, "writeFileBytesAt expects (string, int, bytes, int)")
		}
		path, _ := v.memory.String(args[0].S)
		data, ok := v.memory.BinaryData(args[2])
		if !ok {
			return NullValue(), diag(p, "expected binary data")
		}
		offset, total := args[1].I, args[3].I
		if offset < 0 || total < 0 || offset > total || int64(len(data)) > total-offset || total > int64(^uint(0)>>1) {
			return BoolValue(false), nil
		}
		f, err := os.OpenFile(path, os.O_CREATE|os.O_RDWR, 0644)
		if err != nil {
			return BoolValue(false), nil
		}
		defer f.Close()
		if err = f.Truncate(total); err != nil {
			return BoolValue(false), nil
		}
		n, err := f.WriteAt(data, offset)
		return BoolValue(err == nil && n == len(data)), nil
	case "writeFileHexAt":
		if len(args) != 4 || args[0].Tag != ValueString || args[1].Tag != ValueInt || args[2].Tag != ValueString || args[3].Tag != ValueInt {
			return NullValue(), diag(p, "writeFileHexAt expects (string, int, string, int)")
		}
		path, _ := v.memory.String(args[0].S)
		raw, _ := v.memory.String(args[2].S)
		data, err := hex.DecodeString(raw)
		offset, total := args[1].I, args[3].I
		if err != nil || offset < 0 || total < 0 || offset > total || int64(len(data)) > total-offset || total > int64(^uint(0)>>1) {
			return BoolValue(false), nil
		}
		f, err := os.OpenFile(path, os.O_CREATE|os.O_RDWR, 0644)
		if err != nil {
			return BoolValue(false), nil
		}
		defer f.Close()
		if err = f.Truncate(total); err != nil {
			return BoolValue(false), nil
		}
		n, err := f.WriteAt(data, offset)
		return BoolValue(err == nil && n == len(data)), nil
	case "netJobStart":
		if len(args) != 5 || args[0].Tag != ValueInt || args[1].Tag != ValueString || args[2].Tag != ValueInt || args[3].Tag != ValueString || args[4].Tag != ValueInt {
			return NullValue(), diag(p, "invalid netJobStart arguments")
		}
		host, _ := v.memory.String(args[1].S)
		data, _ := v.memory.String(args[3].S)
		return IntValue(v.startNetJob(args[0].I, host, args[2].I, data, args[4].I)), nil
	case "netJobPoll", "netJobCancel":
		if len(args) != 1 || args[0].Tag != ValueInt {
			return NullValue(), diag(p, "invalid network job ID")
		}
		if name == "netJobCancel" {
			return BoolValue(v.cancelNetJob(args[0].I)), nil
		}
		return v.memory.StringValue(v.pollNetJob(args[0].I)), nil
	case "udpExchangeHex":
		if len(args) != 4 || args[0].Tag != ValueString || args[1].Tag != ValueInt || args[2].Tag != ValueString || args[3].Tag != ValueInt {
			return NullValue(), diag(p, "udpExchangeHex expects (string, int, string, int)")
		}
		host, _ := v.memory.String(args[0].S)
		payload, _ := v.memory.String(args[2].S)
		port, timeout := int(args[1].I), int(args[3].I)
		data, err := hex.DecodeString(payload)
		if err != nil || port < 1 || port > 65535 || timeout < 1 || timeout > 120000 {
			return v.memory.StringValue(""), nil
		}
		network := "udp"
		if strings.HasPrefix(host, "4:") {
			network = "udp4"
			host = host[2:]
		} else if strings.HasPrefix(host, "6:") {
			network = "udp6"
			host = host[2:]
		}
		addr, err := net.ResolveUDPAddr(network, net.JoinHostPort(host, fmt.Sprint(port)))
		if err != nil {
			return v.memory.StringValue(""), nil
		}
		conn, err := net.DialUDP(network, nil, addr)
		if err != nil {
			return v.memory.StringValue(""), nil
		}
		defer conn.Close()
		_ = conn.SetDeadline(time.Now().Add(time.Duration(timeout) * time.Millisecond))
		if _, err = conn.Write(data); err != nil {
			return v.memory.StringValue(""), nil
		}
		buf := make([]byte, 65536)
		n, err := conn.Read(buf)
		if err != nil {
			return v.memory.StringValue(""), nil
		}
		return v.memory.StringValue(hex.EncodeToString(buf[:n])), nil
	case "sha1Bytes":
		if len(args) != 1 {
			return NullValue(), diag(p, "sha1Bytes expects one bytes value")
		}
		b, ok := v.memory.BinaryData(args[0])
		if !ok {
			return NullValue(), diag(p, "expected binary data")
		}
		h := sha1.Sum(b)
		return v.memory.StringValue(hex.EncodeToString(h[:])), nil
	case "sha1Hex":
		if len(args) != 1 || args[0].Tag != ValueString {
			return NullValue(), diag(p, "sha1Hex expects one hex string")
		}
		raw, _ := v.memory.String(args[0].S)
		b, e := hex.DecodeString(raw)
		if e != nil {
			return NullValue(), diag(p, "sha1Hex expects even-length hexadecimal")
		}
		h := sha1.Sum(b)
		return v.memory.StringValue(hex.EncodeToString(h[:])), nil
	case "tcpConnectTimeout":
		if len(args) != 3 || args[0].Tag != ValueString || args[1].Tag != ValueInt || args[2].Tag != ValueInt {
			return NullValue(), diag(p, "tcpConnectTimeout expects (string, int, int)")
		}
		host, _ := v.memory.String(args[0].S)
		timeout := time.Duration(args[2].I) * time.Millisecond
		if timeout < time.Millisecond {
			timeout = time.Millisecond
		}
		c, e := net.DialTimeout("tcp", net.JoinHostPort(host, fmt.Sprintf("%d", args[1].I)), timeout)
		if e != nil {
			return IntValue(-1), nil
		}
		v.connMu.Lock()
		id := v.nextConn
		v.nextConn++
		v.conns[id] = c
		v.connMu.Unlock()
		return IntValue(int64(id)), nil
	case "httpSeedBatchStart":
		if len(args) != 6 || args[0].Tag != ValueString || args[1].Tag != ValueString || args[2].Tag != ValueInt || args[3].Tag != ValueInt || args[4].Tag != ValueInt || args[5].Tag != ValueString {
			return NullValue(), diag(p, "invalid httpSeedBatchStart arguments")
		}
		url, _ := v.memory.String(args[0].S)
		path, _ := v.memory.String(args[1].S)
		hashes, _ := v.memory.String(args[5].S)
		return IntValue(v.startAsyncSeed(url, path, args[2].I, args[3].I, args[4].I, hashes)), nil
	case "httpSeedBatchPoll":
		if len(args) != 1 || args[0].Tag != ValueInt || args[0].I < 0 || args[0].I > 50 {
			return NullValue(), diag(p, "httpSeedBatchPoll timeout must be 0..50 ms")
		}
		return IntValue(v.pollAsyncSeed(args[0].I)), nil
	case "httpSeedBatchCancel":
		if len(args) != 0 {
			return NullValue(), diag(p, "invalid httpSeedBatchCancel arguments")
		}
		return IntValue(v.cancelAsyncSeed()), nil
	case "httpSeedBatch":
		if len(args) != 6 || args[0].Tag != ValueString || args[1].Tag != ValueString || args[2].Tag != ValueInt || args[3].Tag != ValueInt || args[4].Tag != ValueInt || args[5].Tag != ValueString {
			return NullValue(), diag(p, "invalid httpSeedBatch arguments")
		}
		hashes, _ := v.memory.String(args[5].S)
		off, n, total := args[2].I, args[3].I, args[4].I
		count := int64(len(hashes) / 40)
		if len(hashes)%40 != 0 || count < 1 || count > 8 || off < 0 || off >= total || n < 1 || n > 4*1024*1024 || n*count > 16*1024*1024 || count > (total-off-1)/n+1 {
			return IntValue(0), nil
		}
		for i := int64(0); i < count; i++ {
			pos := off + i*n
			size := n
			if total-pos < size {
				size = total - pos
			}
			r, e := v.call("httpSeedPiece", []TJValue{args[0], args[1], IntValue(pos), IntValue(size), args[4], v.memory.StringValue(hashes[i*40 : (i+1)*40])}, p)
			if e != nil {
				return NullValue(), e
			}
			if r.Tag != ValueBool || !r.B {
				return IntValue(i), nil
			}
		}
		return IntValue(count), nil
	case "httpSeedPiece":
		if len(args) != 6 || args[0].Tag != ValueString || args[1].Tag != ValueString || args[2].Tag != ValueInt || args[3].Tag != ValueInt || args[4].Tag != ValueInt || args[5].Tag != ValueString {
			return NullValue(), diag(p, "invalid httpSeedPiece arguments")
		}
		url, _ := v.memory.String(args[0].S)
		path, _ := v.memory.String(args[1].S)
		hash, _ := v.memory.String(args[5].S)
		off, n, total := args[2].I, args[3].I, args[4].I
		if off < 0 || n < 1 || n > 4*1024*1024 || total < off || n > total-off || len(hash) != 40 || (!strings.HasPrefix(url, "http://") && !strings.HasPrefix(url, "https://")) {
			return BoolValue(false), nil
		}
		valid := func(b []byte) bool { h := sha1.Sum(b); return int64(len(b)) == n && hex.EncodeToString(h[:]) == hash }
		if f, e := os.Open(path); e == nil {
			b := make([]byte, int(n))
			st, se := f.Stat()
			_, re := f.ReadAt(b, off)
			f.Close()
			if se == nil && st.Size() == total && re == nil && valid(b) {
				return BoolValue(true), nil
			}
		}
		client := &http.Client{Timeout: 20 * time.Second, CheckRedirect: func(req *http.Request, via []*http.Request) error {
			if len(via) > 3 || (req.URL.Scheme != "http" && req.URL.Scheme != "https") || (strings.HasPrefix(url, "https://") && req.URL.Scheme != "https") {
				return http.ErrUseLastResponse
			}
			return nil
		}}
		req, e := http.NewRequest(http.MethodGet, url, nil)
		if e != nil {
			return BoolValue(false), nil
		}
		req.Header.Set("Range", fmt.Sprintf("bytes=%d-%d", off, off+n-1))
		req.Header.Set("Accept-Encoding", "identity")
		resp, e := client.Do(req)
		if e != nil {
			return BoolValue(false), nil
		}
		defer resp.Body.Close()
		if resp.StatusCode != 206 && !(resp.StatusCode == 200 && off == 0 && n == total) {
			return BoolValue(false), nil
		}
		b, e := io.ReadAll(io.LimitReader(resp.Body, n+1))
		if e != nil || !valid(b) {
			return BoolValue(false), nil
		}
		f, e := os.OpenFile(path, os.O_CREATE|os.O_RDWR, 0644)
		if e != nil {
			return BoolValue(false), nil
		}
		defer f.Close()
		if e = f.Truncate(total); e != nil {
			return BoolValue(false), nil
		}
		z, e := f.WriteAt(b, off)
		return BoolValue(e == nil && int64(z) == n), nil
	case "httpsGetHex", "httpsGetHexWithAgent", "httpsGetRaw":
		count := 1
		if name != "httpsGetHex" {
			count = 2
		}
		if len(args) != count || args[0].Tag != ValueString || (count == 2 && args[1].Tag != ValueString) {
			return NullValue(), diag(p, "%s expects %d string arguments", name, count)
		}
		failure := func(message string) (TJValue, error) {
			if name == "httpsGetRaw" {
				return NullValue(), vmSignal{k: "throw", v: v.memory.StringValue(message)}
			}
			return v.memory.StringValue("0|" + hex.EncodeToString([]byte(message))), nil
		}
		url, _ := v.memory.String(args[0].S)
		if !strings.HasPrefix(url, "https://") && !strings.HasPrefix(url, "http://") {
			return failure("unsupported HTTP URL")
		}
		client := &http.Client{Timeout: 20 * time.Second, CheckRedirect: func(req *http.Request, via []*http.Request) error { return http.ErrUseLastResponse }}
		req, err := http.NewRequest(http.MethodGet, url, nil)
		if err != nil {
			return failure(err.Error())
		}
		validAgent := func(s string) bool {
			if len(s) > 1024 {
				return false
			}
			for _, c := range []byte(s) {
				if c < 32 || c == 127 {
					return false
				}
			}
			return true
		}
		agent := knob.HTTPUserAgent.Get()
		if agent == "" || !validAgent(agent) {
			agent = "TJ-HTTP/1.0"
		}
		if count == 2 {
			custom, _ := v.memory.String(args[1].S)
			if !validAgent(custom) {
				return failure("invalid HTTP user agent")
			}
			if custom != "" {
				agent = custom
			}
		}
		req.Header.Set("User-Agent", agent)
		req.Header.Set("Accept", "*/*")
		resp, err := client.Do(req)
		if err != nil {
			return failure(err.Error())
		}
		defer resp.Body.Close()
		body, err := io.ReadAll(io.LimitReader(resp.Body, 4*1024*1024+1))
		if err != nil || len(body) > 4*1024*1024 {
			return failure("HTTP response read failed or exceeded limit")
		}
		if name == "httpsGetRaw" {
			return v.memory.NewArray([]TJValue{IntValue(int64(resp.StatusCode)), v.memory.BytesValue(string(body))}), nil
		}
		return v.memory.StringValue(fmt.Sprintf("%d|%s", resp.StatusCode, hex.EncodeToString(body))), nil
	case "tcpConnect":
		if len(args) != 2 || args[0].Tag != ValueString || args[1].Tag != ValueInt {
			return NullValue(), diag(p, "tcpConnect expects (string, int)")
		}
		host, _ := v.memory.String(args[0].S)
		c, e := net.DialTimeout("tcp", net.JoinHostPort(host, fmt.Sprintf("%d", args[1].I)), 5*time.Second)
		if e != nil {
			return IntValue(-1), nil
		}
		v.connMu.Lock()
		id := v.nextConn
		v.nextConn++
		v.conns[id] = c
		v.connMu.Unlock()
		return IntValue(int64(id)), nil
	case "tcpPollMany":
		if len(args) != 3 || args[2].Tag != ValueInt {
			return NullValue(), diag(p, "invalid tcpPollMany arguments")
		}
		f, ok := v.memory.Object(args[0])
		w, ok2 := v.memory.Object(args[1])
		ms := args[2].I
		if !ok || !ok2 || f.Kind != ObjectArray || w.Kind != ObjectArray || len(f.Array) != len(w.Array) || len(f.Array) > 1024 || ms < 0 || ms > 120000 {
			return NullValue(), diag(p, "invalid tcpPollMany arguments")
		}
		result := make([]TJValue, len(f.Array))
		fds := make([]int, len(f.Array))
		var rset, wset, eset syscall.FdSet
		maxfd := -1
		immediate := false
		for i, x := range f.Array {
			fds[i] = -1
			result[i] = IntValue(0)
			if x.Tag != ValueInt || x.I < -1 || w.Array[i].Tag != ValueInt || w.Array[i].I < 0 || w.Array[i].I > 3 {
				return NullValue(), diag(p, "invalid tcpPollMany descriptor or interest")
			}
			if x.I < 0 {
				continue
			}
			id := int(x.I)
			v.connMu.Lock()
			c := v.conns[id]
			dialing := v.dialing[id] != nil
			pending := len(v.connPending[id]) > 0
			v.connMu.Unlock()
			if c == nil {
				if !dialing {
					result[i] = IntValue(4)
					immediate = true
				}
				continue
			}
			tc, yes := c.(*net.TCPConn)
			if !yes {
				result[i] = IntValue(4)
				immediate = true
				continue
			}
			raw, err := tc.SyscallConn()
			if err != nil {
				result[i] = IntValue(4)
				immediate = true
				continue
			}
			fd := -1
			err = raw.Control(func(d uintptr) { fd = int(d) })
			if err != nil || fd < 0 || fd >= 1024 {
				result[i] = IntValue(4)
				immediate = true
				continue
			}
			fds[i] = fd
			if fd > maxfd {
				maxfd = fd
			}
			if w.Array[i].I&1 != 0 {
				tjFdSet(&rset, fd)
				if pending {
					result[i] = IntValue(1)
					immediate = true
				}
			}
			if w.Array[i].I&2 != 0 {
				tjFdSet(&wset, fd)
			}
			tjFdSet(&eset, fd)
		}
		if immediate {
			ms = 0
		}
		tv := syscall.NsecToTimeval(ms * 1000000)
		err := tjSelect(maxfd+1, &rset, &wset, &eset, &tv)
		for i, fd := range fds {
			if fd < 0 {
				continue
			}
			bits := result[i].I
			if err != nil && err != syscall.EINTR {
				bits |= 4
			}
			if err == nil {
				if tjFdIsSet(&rset, fd) {
					bits |= 1
				}
				if tjFdIsSet(&wset, fd) {
					bits |= 2
				}
				if tjFdIsSet(&eset, fd) {
					bits |= 4
				}
			}
			result[i] = IntValue(bits)
		}
		return v.memory.NewArray(result), nil
	case "tcpConnectStart":
		if len(args) != 2 || args[0].Tag != ValueString || args[1].Tag != ValueInt {
			return NullValue(), diag(p, "invalid tcpConnectStart arguments")
		}
		host, _ := v.memory.String(args[0].S)
		port := args[1].I
		if net.ParseIP(host) == nil || port < 1 || port > 65535 {
			return IntValue(-1), nil
		}
		ctx, cancel := context.WithCancel(context.Background())
		v.connMu.Lock()
		id := v.nextConn
		v.nextConn++
		v.dialing[id] = cancel
		v.connMu.Unlock()
		go func() {
			c, e := (&net.Dialer{Timeout: 60 * time.Second}).DialContext(ctx, "tcp", net.JoinHostPort(host, fmt.Sprint(port)))
			v.connMu.Lock()
			defer v.connMu.Unlock()
			if _, ok := v.dialing[id]; !ok {
				if c != nil {
					c.Close()
				}
				return
			}
			delete(v.dialing, id)
			cancel()
			if e == nil {
				v.conns[id] = c
			}
		}()
		return IntValue(int64(id)), nil
	case "tcpConnectStatus":
		if len(args) != 1 || args[0].Tag != ValueInt {
			return NullValue(), diag(p, "invalid tcpConnectStatus arguments")
		}
		v.connMu.Lock()
		defer v.connMu.Unlock()
		id := int(args[0].I)
		if v.conns[id] != nil {
			return IntValue(1), nil
		}
		if v.dialing[id] != nil {
			return IntValue(0), nil
		}
		return IntValue(-1), nil
	case "tcpSendSomeBytes", "tcpRecvInto":
		if len(args) != 3 || args[0].Tag != ValueInt || args[2].Tag != ValueInt {
			return NullValue(), diag(p, "invalid nonblocking I/O arguments")
		}
		id := int(args[0].I)
		v.connMu.Lock()
		c := v.conns[id]
		v.connMu.Unlock()
		tc, ok := c.(*net.TCPConn)
		if !ok {
			return IntValue(-1), nil
		}
		raw, e := tc.SyscallConn()
		if e != nil {
			return IntValue(-1), nil
		}
		var n int
		var err error
		if name == "tcpSendSomeBytes" {
			b, ok := v.memory.BinaryData(args[1])
			off := args[2].I
			if !ok || off < 0 || off > int64(len(b)) {
				return IntValue(-1), nil
			}
			if off == int64(len(b)) {
				return IntValue(0), nil
			}
			e = raw.Control(func(fd uintptr) { n, err = syscall.Write(int(fd), b[off:]) })
		} else {
			o, ok := v.memory.Object(args[1])
			max := args[2].I
			if !ok || o.Kind != ObjectBytearray || max < 1 || max > 1048576 || int64(len(o.Binary))+max > 64*1024*1024 {
				return IntValue(-1), nil
			}
			b := make([]byte, int(max))
			v.connMu.Lock()
			pending := v.connPending[id]
			n = copy(b, pending)
			v.connPending[id] = pending[n:]
			v.connMu.Unlock()
			if n == 0 {
				e = raw.Control(func(fd uintptr) { n, err = syscall.Read(int(fd), b) })
			}
			if n > 0 {
				o.Binary = append(o.Binary, b[:n]...)
			}
		}
		if e != nil {
			return IntValue(-1), nil
		}
		if n > 0 {
			return IntValue(int64(n)), nil
		}
		if err == syscall.EAGAIN || err == syscall.EWOULDBLOCK || err == syscall.EINTR {
			return IntValue(0), nil
		}
		return IntValue(-1), nil
	case "tcpSendBytes":
		if len(args) != 2 || args[0].Tag != ValueInt {
			return NullValue(), diag(p, "tcpSendBytes expects (int, bytes)")
		}
		b, ok := v.memory.BinaryData(args[1])
		if !ok {
			return NullValue(), diag(p, "expected binary data")
		}
		v.connMu.Lock()
		c := v.conns[int(args[0].I)]
		v.connMu.Unlock()
		if c == nil {
			return BoolValue(false), nil
		}
		for len(b) > 0 {
			n, e := c.Write(b)
			if e != nil || n <= 0 {
				return BoolValue(false), nil
			}
			b = b[n:]
		}
		return BoolValue(true), nil
	case "tcpSendHex":
		if len(args) != 2 || args[0].Tag != ValueInt || args[1].Tag != ValueString {
			return NullValue(), diag(p, "tcpSendHex expects (int, string)")
		}
		raw, _ := v.memory.String(args[1].S)
		b, e := hex.DecodeString(raw)
		if e != nil {
			return BoolValue(false), nil
		}
		v.connMu.Lock()
		c := v.conns[int(args[0].I)]
		v.connMu.Unlock()
		if c == nil {
			return BoolValue(false), nil
		}
		_, e = c.Write(b)
		return BoolValue(e == nil), nil
	case "tcpRecvBytes":
		if len(args) != 2 || args[0].Tag != ValueInt || args[1].Tag != ValueInt {
			return NullValue(), diag(p, "tcpRecvBytes expects (int, int)")
		}
		v.connMu.Lock()
		c := v.conns[int(args[0].I)]
		v.connMu.Unlock()
		if c == nil {
			return v.memory.BytesValue(""), nil
		}
		n := int(args[1].I)
		if n < 0 || n > 1048576 {
			return NullValue(), diag(p, "tcpRecvBytes maxBytes out of range")
		}
		b := make([]byte, n)
		v.connMu.Lock()
		pending := v.connPending[int(args[0].I)]
		take := n
		if take > len(pending) {
			take = len(pending)
		}
		v.connPending[int(args[0].I)] = pending[take:]
		v.connMu.Unlock()
		z := copy(b, pending)
		if z == 0 {
			got, e := c.Read(b)
			z = got
			if e != nil && z == 0 {
				return v.memory.BytesValue(""), nil
			}
		}
		return v.memory.BytesValue(string(b[:z])), nil
	case "tcpRecvHex":
		if len(args) != 2 || args[0].Tag != ValueInt || args[1].Tag != ValueInt {
			return NullValue(), diag(p, "tcpRecvHex expects (int, int)")
		}
		v.connMu.Lock()
		c := v.conns[int(args[0].I)]
		v.connMu.Unlock()
		if c == nil {
			return v.memory.StringValue(""), nil
		}
		n := int(args[1].I)
		if n < 0 || n > 1048576 {
			return NullValue(), diag(p, "tcpRecvHex maxBytes out of range")
		}
		b := make([]byte, n)
		v.connMu.Lock()
		pending := v.connPending[int(args[0].I)]
		v.connPending[int(args[0].I)] = nil
		v.connMu.Unlock()
		z := copy(b, pending)
		if z == 0 {
			got, e := c.Read(b)
			z = got
			if e != nil && z == 0 {
				return v.memory.StringValue(""), nil
			}
		}
		return v.memory.StringValue(hex.EncodeToString(b[:z])), nil
	case "tcpPollReadable":
		if len(args) != 2 || args[0].Tag != ValueInt || args[1].Tag != ValueInt {
			return NullValue(), diag(p, "tcpPollReadable expects (int, int)")
		}
		v.connMu.Lock()
		c := v.conns[int(args[0].I)]
		pending := len(v.connPending[int(args[0].I)]) > 0
		v.connMu.Unlock()
		if c == nil {
			return IntValue(-1), nil
		}
		if pending {
			return IntValue(1), nil
		}
		ms := args[1].I
		if ms < 0 || ms > 120000 {
			return IntValue(-1), nil
		}
		_ = c.SetReadDeadline(time.Now().Add(time.Duration(ms) * time.Millisecond))
		one := []byte{0}
		n, e := c.Read(one)
		_ = c.SetReadDeadline(time.Time{})
		if n > 0 {
			v.connMu.Lock()
			v.connPending[int(args[0].I)] = append(v.connPending[int(args[0].I)], one[:n]...)
			v.connMu.Unlock()
			return IntValue(1), nil
		}
		if ne, ok := e.(net.Error); ok && ne.Timeout() {
			return IntValue(0), nil
		}
		return IntValue(-1), nil
	case "makeDirs":
		if len(args) != 1 || args[0].Tag != ValueString {
			return NullValue(), diag(p, "makeDirs expects one path")
		}
		path, _ := v.memory.String(args[0].S)
		return BoolValue(os.MkdirAll(path, 0777) == nil), nil
	case "tcpClose":
		if len(args) != 1 || args[0].Tag != ValueInt {
			return NullValue(), diag(p, "tcpClose expects one int")
		}
		v.connMu.Lock()
		c := v.conns[int(args[0].I)]
		cancel := v.dialing[int(args[0].I)]
		delete(v.dialing, int(args[0].I))
		if cancel != nil {
			cancel()
		}
		delete(v.conns, int(args[0].I))
		delete(v.connPending, int(args[0].I))
		v.connMu.Unlock()
		if c == nil {
			return BoolValue(cancel != nil), nil
		}
		return BoolValue(c.Close() == nil), nil
	case "print", "println":
		parts := make([]string, len(args))
		for i, a := range args {
			parts[i] = v.memory.Format(a)
		}
		text := strings.Join(parts, " ")
		if name == "println" {
			fmt.Fprintln(os.Stdout, text)
		} else {
			fmt.Fprint(os.Stdout, text)
		}
		return NullValue(), nil
	case "push":
		if len(args) != 2 {
			return NullValue(), diag(p, "push expects an array and a value")
		}
		o, ok := v.memory.Object(args[0])
		if !ok || o.Kind != ObjectArray {
			return NullValue(), diag(p, "push expects array")
		}
		if o.CompilerSealed {
			return NullValue(), diag(p, "compiler-sealed object is read-only")
		}
		o.Array = append(o.Array, args[1])
		return NullValue(), nil
	case "len":
		if len(args) != 1 {
			return NullValue(), diag(p, "len expects exactly 1 argument")
		}
		x := args[0]
		if x.Tag == ValueBytes {
			s, _ := v.memory.String(x.S)
			return IntValue(int64(len(s))), nil
		}
		if x.Tag == ValueString {
			s, _ := v.memory.String(x.S)
			return IntValue(int64(utf8.RuneCountInString(s))), nil
		}
		o, ok := v.memory.Object(x)
		if ok {
			switch o.Kind {
			case ObjectBytearray:
				return IntValue(int64(len(o.Binary))), nil
			case ObjectArray:
				return IntValue(int64(len(o.Array))), nil
			case ObjectMap:
				return IntValue(int64(len(o.Entries))), nil
			}
		}
		return NullValue(), diag(p, "len expects string, array, or map")
	case "ord", "charAt", "substr", "split", "joinStrings", "toLower", "isDigit", "isLetter", "isSpace":
		if name == "joinStrings" {
			o, ok := v.memory.Object(args[0])
			if !ok || o.Kind != ObjectArray {
				return NullValue(), diag(p, "joinStrings expects array")
			}
			sep, _ := v.memory.String(args[1].S)
			parts := make([]string, len(o.Array))
			for i, a := range o.Array {
				if a.Tag != ValueString {
					return NullValue(), diag(p, "joinStrings expects strings")
				}
				parts[i], _ = v.memory.String(a.S)
			}
			return v.memory.StringValue(strings.Join(parts, sep)), nil
		}
		x, _ := v.memory.String(args[0].S)
		switch name {
		case "ord":
			if x == "" {
				return IntValue(0), nil
			}
			r, _ := utf8.DecodeRuneInString(x)
			return IntValue(int64(r)), nil
		case "charAt":
			r := []rune(x)
			i := args[1].I
			if i < 0 || i >= int64(len(r)) {
				return NullValue(), diag(p, "string index out of range")
			}
			return v.memory.StringValue(string(r[i])), nil
		case "substr":
			r := []rune(x)
			i, n := args[1].I, args[2].I
			if i < 0 {
				i = 0
			}
			if i > int64(len(r)) {
				i = int64(len(r))
			}
			if n < 0 {
				n = 0
			}
			if n > int64(len(r))-i {
				n = int64(len(r)) - i
			}
			return v.memory.StringValue(string(r[i : i+n])), nil
		case "split":
			sep, _ := v.memory.String(args[1].S)
			parts := []string{x}
			if sep != "" {
				parts = strings.Split(x, sep)
			}
			a := make([]TJValue, len(parts))
			for i, p := range parts {
				a[i] = v.memory.StringValue(p)
			}
			return v.memory.NewArray(a), nil
		case "toLower":
			return v.memory.StringValue(unicodeTransform(x, "lower")), nil
		case "isDigit", "isLetter", "isSpace":
			if x == "" {
				return BoolValue(false), nil
			}
			r, _ := utf8.DecodeRuneInString(x)
			if name == "isDigit" {
				return BoolValue(unicodeIsDigit(r)), nil
			}
			if name == "isLetter" {
				return BoolValue(unicodeIsLetter(r)), nil
			}
			return BoolValue(unicodeIsSpace(r)), nil
		}
		return NullValue(), diag(p, "unknown text operation")

	case "toUpper":
		if len(args) != 1 || args[0].Tag != ValueString {
			return NullValue(), diag(p, "toUpper expects one string argument")
		}
		s, _ := v.memory.String(args[0].S)
		return v.memory.StringValue(unicodeTransform(s, "upper")), nil
	default:
		return NullValue(), diag(p, "unknown function '%s'", name)
	}
}
func (v *VM) HeapStats() (int, uint64, uint64, uint64) {
	objects, allocations, collections, reclaimed, _ := v.memory.Stats()
	return objects, allocations, collections, reclaimed
}
func (v *VM) InternedStringCount() int     { _, _, _, _, n := v.memory.Stats(); return n }
func (v *VM) CollectGarbage()              { v.memory.Collect(v.roots(nil)) }
func (v *VM) StringValue(s string) TJValue { return v.memory.StringValue(s) }
func applyTJBinary(op string, a, b TJValue, m *TJMemory) (TJValue, error) {
	if fixedVMWidth(a.Tag) > 0 || fixedVMWidth(b.Tag) > 0 {
		return applyFixedVM(op, a, b, m)
	}
	if isBitwiseBinary(op) {
		if a.Tag != ValueInt || b.Tag != ValueInt {
			return NullValue(), fmt.Errorf("operator %s requires int operands", op)
		}
		switch op {
		case "&":
			return IntValue(a.I & b.I), nil
		case "|":
			return IntValue(a.I | b.I), nil
		case "^":
			return IntValue(a.I ^ b.I), nil
		case "<<", ">>":
			if b.I < 0 || b.I >= 64 {
				return vmRuntimeError(m, shiftErrorCode, shiftErrorMessage)
			}
			if op == "<<" {
				return IntValue(a.I << uint(b.I)), nil
			}
			return IntValue(a.I >> uint(b.I)), nil
		}
	}
	switch op {
	case "==":
		if a.Tag == ValueFloat && b.Tag == ValueFloat {
			return BoolValue(a.F == b.F), nil
		}
		return BoolValue(EqualValue(a, b)), nil
	case "!=":
		if a.Tag == ValueFloat && b.Tag == ValueFloat {
			return BoolValue(a.F != b.F), nil
		}
		return BoolValue(!EqualValue(a, b)), nil
	case "+":
		if (a.Tag == ValueInt || a.Tag == ValueFloat) && (b.Tag == ValueInt || b.Tag == ValueFloat) && (a.Tag != b.Tag) {
			af, bf := float64(a.I), float64(b.I)
			if a.Tag == ValueFloat {
				af = a.F
			}
			if b.Tag == ValueFloat {
				bf = b.F
			}
			switch op {
			case "-":
				return FloatValue(af - bf), nil
			case "*":
				return FloatValue(af * bf), nil
			case "/":
				if bf == 0 {
					return NullValue(), fmt.Errorf("division by zero")
				}
				return FloatValue(af / bf), nil
			case "<":
				return BoolValue(af < bf), nil
			case ">":
				return BoolValue(af > bf), nil
			case "<=":
				return BoolValue(af <= bf), nil
			case ">=":
				return BoolValue(af >= bf), nil
			}
		}
		if a.Tag == ValueString && b.Tag == ValueString && m != nil {
			x, _ := m.String(a.S)
			y, _ := m.String(b.S)
			return m.StringValue(x + y), nil
		}
		if a.Tag == ValueInt && b.Tag == ValueInt {
			return IntValue(a.I + b.I), nil
		}
		if a.Tag == ValueFloat && b.Tag == ValueFloat {
			return FloatValue(a.F + b.F), nil
		}
		if a.Tag == ValueInt && b.Tag == ValueFloat {
			return FloatValue(float64(a.I) + b.F), nil
		}
		if a.Tag == ValueFloat && b.Tag == ValueInt {
			return FloatValue(a.F + float64(b.I)), nil
		}
	case "-", "*", "/", "%", "<", ">", "<=", ">=":
		if a.Tag == ValueInt && b.Tag == ValueInt {
			switch op {
			case "-":
				return IntValue(a.I - b.I), nil
			case "*":
				return IntValue(a.I * b.I), nil
			case "/":
				if b.I == 0 {
					return vmRuntimeError(m, "DivisionByZero", "division by zero")
				}
				return IntValue(a.I / b.I), nil
			case "%":
				if b.I == 0 {
					return vmRuntimeError(m, "DivisionByZero", "division by zero")
				}
				return IntValue(a.I % b.I), nil
			case "<":
				return BoolValue(a.I < b.I), nil
			case ">":
				return BoolValue(a.I > b.I), nil
			case "<=":
				return BoolValue(a.I <= b.I), nil
			case ">=":
				return BoolValue(a.I >= b.I), nil
			}
		}
		if a.Tag == ValueFloat && b.Tag == ValueFloat {
			switch op {
			case "-":
				return FloatValue(a.F - b.F), nil
			case "*":
				return FloatValue(a.F * b.F), nil
			case "/":
				if b.F == 0 {
					return NullValue(), fmt.Errorf("division by zero")
				}
				return FloatValue(a.F / b.F), nil
			case "<":
				return BoolValue(a.F < b.F), nil
			case ">":
				return BoolValue(a.F > b.F), nil
			case "<=":
				return BoolValue(a.F <= b.F), nil
			case ">=":
				return BoolValue(a.F >= b.F), nil
			}
		}
		if (a.Tag == ValueInt || a.Tag == ValueFloat) && (b.Tag == ValueInt || b.Tag == ValueFloat) && (a.Tag != b.Tag) {
			af, bf := float64(a.I), float64(b.I)
			if a.Tag == ValueFloat {
				af = a.F
			}
			if b.Tag == ValueFloat {
				bf = b.F
			}
			switch op {
			case "-":
				return FloatValue(af - bf), nil
			case "*":
				return FloatValue(af * bf), nil
			case "/":
				if bf == 0 {
					return NullValue(), fmt.Errorf("division by zero")
				}
				return FloatValue(af / bf), nil
			case "<":
				return BoolValue(af < bf), nil
			case ">":
				return BoolValue(af > bf), nil
			case "<=":
				return BoolValue(af <= bf), nil
			case ">=":
				return BoolValue(af >= bf), nil
			}
		}
		if a.Tag == ValueString && b.Tag == ValueString && m != nil {
			x, _ := m.String(a.S)
			y, _ := m.String(b.S)
			switch op {
			case "<":
				return BoolValue(x < y), nil
			case ">":
				return BoolValue(x > y), nil
			case "<=":
				return BoolValue(x <= y), nil
			case ">=":
				return BoolValue(x >= y), nil
			}
		}
	}
	return NullValue(), fmt.Errorf("operator %s is not defined for %s and %s", op, a.String(), b.String())
}
func defaultTJValue(m *TJMemory, typ string) TJValue {
	if fixedSource(typ) {
		return fixedVMValue(fixedVMTag(typ), 0)
	}
	switch typ {
	case "int", "int64":
		return IntValue(0)
	case "float", "float64":
		return FloatValue(0)
	case "bool":
		return BoolValue(false)
	case "string":
		return m.StringValue("")
	}
	if strings.HasPrefix(typ, "[]") {
		return m.NewArray(nil)
	}
	if strings.HasPrefix(typ, "map[") {
		return m.NewMap(nil)
	}
	return NullValue()
}
func checkTJValueType(m *TJMemory, v TJValue, t string) error {
	if fixedSource(t) && v.Tag == fixedVMTag(t) {
		return nil
	}
	switch t {
	case "Task":
		if v.Tag == ValueTask {
			return nil
		}
	case "Error":
		if o, ok := m.Object(v); ok && o.Kind == ObjectError {
			return nil
		}
	case "", "any":
		return nil
	case "void":
		if v.Tag == ValueNull {
			return nil
		}
	case "int", "int64":
		if v.Tag == ValueInt {
			return nil
		}
	case "float", "float64":
		if v.Tag == ValueFloat || v.Tag == ValueInt {
			return nil
		}
	case "bool":
		if v.Tag == ValueBool {
			return nil
		}
	case "bytearray":
		if o, ok := m.Object(v); ok && o.Kind == ObjectBytearray {
			return nil
		}
	case "bytes":
		if v.Tag == ValueBytes {
			return nil
		}
	case "string":
		if v.Tag == ValueString {
			return nil
		}
	default:
		if strings.HasPrefix(t, "[]") {
			if o, ok := m.Object(v); ok && o.Kind == ObjectArray {
				return nil
			}
		}
		if strings.HasPrefix(t, "map[") {
			if o, ok := m.Object(v); ok && o.Kind == ObjectMap {
				return nil
			}
		}
		if o, ok := m.Object(v); ok && o.Kind == ObjectStruct && o.TypeName == t {
			return nil
		}
	}
	return fmt.Errorf("expected %s, got %s", t, m.Format(v))
}

func allRunes(s string, test func(rune) bool) bool {
	for _, r := range s {
		if !test(r) {
			return false
		}
	}
	return true
}
