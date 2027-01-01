package tj

import (
	"strconv"
	"strings"

	"tjlang/internal/tj/knob"
)

type binaryMethod struct {
	args                 []string
	ret, symbol, builtin string
}

type signature struct {
	params []sourceTypeID
	ret    sourceTypeID
}
type sourceSymbol struct {
	id      int
	typ     sourceTypeID
	mutable bool
}

// A shared sugar node can appear in more than one lexical scope. Mark it
// ambiguous rather than publishing a wrong ID; the legacy scoped lookup
// remains the safe fallback for those nodes.
func recordSymbol(ref *int, id int) {
	if ref == nil {
		return
	}
	if *ref == 0 || *ref == id {
		*ref = id
	} else {
		*ref = -1
	}
}
func symbolKey(ref *int) string {
	if ref != nil && *ref > 0 {
		return "\x00symbol:" + strconv.Itoa(*ref)
	}
	return ""
}

type checker struct {
	enums            *enumLower
	funcs            map[string]signature
	structs          map[string]map[string]string
	classes          map[string]ClassDecl
	currentClass     string
	currentFunction  string
	vars             []map[string]sourceSymbol
	nextSymbol       int
	types            sourceTypePool
	ret              string
	loops            int
	resolvedCallable bool
}

func superReceiver(e Expr) bool {
	if n, ok := e.(Name); ok {
		return n.S == "super"
	}
	if call, ok := e.(Call); ok && len(call.Args) == 0 {
		if n, ok := call.F.(Name); ok {
			return n.S == "super"
		}
	}
	return false
}
func (c *checker) isSubclass(child, parent string) bool {
	seen := map[string]bool{}
	for child != "" && !seen[child] {
		if child == parent {
			return true
		}
		seen[child] = true
		cl, ok := c.classes[child]
		if !ok {
			return false
		}
		child = cl.Parent
	}
	return false
}
func (c *checker) classMethod(class, name string) (string, ClassMethod, bool) {
	seen := map[string]bool{}
	for class != "" && !seen[class] {
		seen[class] = true
		cl, ok := c.classes[class]
		if !ok {
			return "", ClassMethod{}, false
		}
		for _, m := range cl.Methods {
			if m.Fn.Name == name {
				return class, m, true
			}
		}
		class = cl.Parent
	}
	return "", ClassMethod{}, false
}
func rangeClassMethods(c *checker, class string) map[string]ClassMethod {
	out := map[string]ClassMethod{}
	seen := map[string]bool{}
	var walk func(string)
	walk = func(n string) {
		if n == "" || seen[n] {
			return
		}
		seen[n] = true
		cl, ok := c.classes[n]
		if !ok {
			return
		}
		walk(cl.Parent)
		for _, m := range cl.Methods {
			out[m.Fn.Name] = m
		}
	}
	walk(class)
	return out
}
func (c *checker) classFields(class string) map[string]string {
	out := map[string]string{}
	seen := map[string]bool{}
	var walk func(string)
	walk = func(n string) {
		if n == "" || seen[n] {
			return
		}
		seen[n] = true
		cl, ok := c.classes[n]
		if !ok {
			return
		}
		walk(cl.Parent)
		for _, f := range cl.Fields {
			out[f.Name] = f.Type
		}
	}
	walk(class)
	return out
}

func (c *checker) fieldAccess(class, field string, pos Pos) error {
	seen := map[string]bool{}
	for n := class; n != "" && !seen[n]; {
		seen[n] = true
		cl, ok := c.classes[n]
		if !ok {
			break
		}
		for _, f := range cl.Fields {
			if f.Name == field {
				if f.Visibility == "private" && c.currentClass != n {
					return diag(pos, "field %s.%s is private", n, field)
				}
				if f.Visibility == "protected" && !c.isSubclass(c.currentClass, n) {
					return diag(pos, "field %s.%s is protected", n, field)
				}
				return nil
			}
		}
		n = cl.Parent
	}
	return nil
}
func (c *checker) assignable(want, got string) bool {
	w, g := c.types.intern(want), c.types.intern(got)
	return (w != 0 && w == g) || compatible(want, got) || c.isSubclass(got, want) || implementsInterface(c.classes, got, want)
}

// Compound assignments must have a valid arithmetic result for their target.
// Fresh, untyped array literals may be initialized in a typed context. Existing
// mutable array references are invariant, including []any.
// Private checked AST operation, never accepted by the source parser.
const numericMapKeyCast = "__tj_numeric_map_key_float"

func widenMapKey(key Expr, want, got string) Expr {
	if want == "float64" && got == "int" {
		return Unary{base{key.At()}, numericMapKeyCast, key}
	}
	return key
}
func checkedIndexKey(x Index) Expr {
	if x.WidenKey != nil && *x.WidenKey {
		return widenMapKey(x.I, "float64", "int")
	}
	return x.I
}
func (c *checker) assignableExpr(want, got string, e Expr) bool {
	if c.assignable(want, got) {
		return true
	}
	node := c.types.node(c.types.intern(want))
	if m, ok := e.(MapLit); ok && node.Kind == sourceMap {
		k, v := c.types.spelling(node.Key), c.types.spelling(node.Element)
		for i, key := range m.Keys {
			kt, err := c.expr(key)
			if err != nil || !c.assignableExpr(k, kt, key) {
				return false
			}
			m.Keys[i] = widenMapKey(key, k, kt)
			vt, err := c.expr(m.Vals[i])
			if err != nil || !c.assignableExpr(v, vt, m.Vals[i]) {
				return false
			}
		}
		return true
	}
	a, ok := e.(Array)
	if !ok || a.Type != "" || node.Kind != sourceArray {
		return false
	}
	for _, item := range a.Items {
		t, err := c.expr(item)
		if err != nil || !c.assignableExpr(c.types.spelling(node.Element), t, item) {
			return false
		}
	}
	return true
}
func (c *checker) assignmentCompatible(op, want, got string) bool {
	if op == "=" || op == ":=" {
		return c.assignable(want, got)
	}
	if fixedSource(want) || fixedSource(got) {
		if (op == "++" || op == "--") && fixedSource(want) && got == "int" {
			return true
		}
		if len(op) < 2 {
			return false
		}
		_, ok := fixedResult(strings.TrimSuffix(op, "="), want, got)
		return ok
	}
	if op == "+=" && want == "string" && got == "string" {
		return true
	}
	integer := func(t string) bool { return t == "int" || t == "int64" }
	floating := func(t string) bool { return t == "float" || t == "float64" }
	if op == "%=" || isBitwiseAssignment(op) {
		return integer(want) && integer(got)
	}
	switch op {
	case "+=", "-=", "*=", "/=", "++", "--":
		return (integer(want) && integer(got)) || (floating(want) && (integer(got) || floating(got)))
	}
	return false
}

func Check(p *Program) error {
	p.checkedTypes = nil
	var enums enumLower
	if err := enums.prepare(p); err != nil {
		return err
	}
	if err := lowerSourceSugar(p); err != nil {
		return err
	}
	if err := prepareClassFeatures(p); err != nil {
		return err
	}
	c := &checker{enums: &enums, funcs: map[string]signature{}, structs: map[string]map[string]string{}, classes: map[string]ClassDecl{}, types: sourceTypePool{registered: p.templateShapes, decodeABI: knob.CompilerTypeDecode.Get() == "1"}}
	for _, s := range p.Stmts {
		switch x := s.(type) {
		case FnDecl:
			if fixedSource(x.Name) || x.Name == "int" || x.Name == "int64" {
				return diag(x.At(), "reserved integer conversion name %s", x.Name)
			}
			ps := []sourceTypeID{}
			for _, a := range x.Params {
				ps = append(ps, c.types.intern(a.Type))
			}
			c.funcs[x.Name] = signature{ps, c.types.intern(x.Ret)}
		case StructDecl:
			if x.Name == "Task" || x.Name == "Error" || fixedSource(x.Name) {
				return diag(x.At(), "%s is a built-in type", x.Name)
			}
			m := map[string]string{}
			for _, f := range x.Fields {
				m[f.Name] = f.Type
			}
			c.structs[x.Name] = m
		case ClassDecl:
			if x.Name == "Task" || x.Name == "Error" || fixedSource(x.Name) {
				return diag(x.At(), "%s is a built-in type", x.Name)
			}
			c.classes[x.Name] = x
		}
	}
	for name, cl := range c.classes {
		if cl.Parent != "" {
			if p, ok := c.classes[cl.Parent]; !ok || p.Flavor == "interface" {
				return diag(cl.At(), "unknown parent class '%s'", cl.Parent)
			}
		}
		seen := map[string]bool{}
		cur := name
		for cur != "" {
			if seen[cur] {
				return diag(cl.At(), "inheritance cycle involving class '%s'", cur)
			}
			seen[cur] = true
			parent, ok := c.classes[cur]
			if !ok {
				break
			}
			cur = parent.Parent
		}
		c.structs[name] = c.classFields(name)
	}
	for _, decl := range p.Stmts {
		switch x := decl.(type) {
		case StructDecl:
			for _, f := range x.Fields {
				if fixedSource(f.Type) {
					return diag(x.At(), "fixed-width scalar fields are not supported in this preview")
				}
				if f.Type == "void" || !c.knownType(f.Type) {
					return diag(x.At(), "unknown or invalid field type %s.%s: %s", x.Name, f.Name, f.Type)
				}
			}
		case ClassDecl:
			for _, f := range x.Fields {
				if fixedSource(f.Type) {
					return diag(x.At(), "fixed-width scalar fields are not supported in this preview")
				}
				if f.Type == "void" || !c.knownType(f.Type) {
					return diag(x.At(), "unknown or invalid field type %s.%s: %s", x.Name, f.Name, f.Type)
				}
			}
			for _, m := range x.Methods {
				if m.Fn.Ret != "Self" && !c.knownType(m.Fn.Ret) {
					return diag(x.At(), "unknown return type %s", m.Fn.Ret)
				}
				for _, a := range m.Fn.Params {
					if a.Type != "Self" && (a.Type == "void" || !c.knownType(a.Type)) {
						return diag(x.At(), "unknown or invalid parameter type %s", a.Type)
					}
				}
			}
		}
	}
	if e := c.validateContracts(); e != nil {
		return e
	}
	for name := range c.classes {
		for method, m := range rangeClassMethods(c, name) {
			ps := []sourceTypeID{}
			for _, a := range m.Fn.Params {
				ps = append(ps, c.types.intern(a.Type))
			}
			c.funcs[name+"."+method] = signature{ps, c.types.intern(m.Fn.Ret)}
		}
	}
	// Mutable module declarations have a compilation-wide binding.
	globals := map[int]moduleGlobal{}
	c.push()
	for i, s := range p.Stmts {
		if x, ok := s.(VarDecl); ok && strings.HasPrefix(x.Name, "__tj_local_ns_") && !isModuleGlobal(x) {
			return diag(x.At(), "namespace global must be mutable")
		}
		if x, ok := s.(VarDecl); ok && isModuleGlobal(x) {
			if _, ok := c.funcs[x.Name]; ok {
				return diag(x.At(), "module global conflicts with function %s", x.Name)
			}
			if _, ok := c.structs[x.Name]; ok {
				return diag(x.At(), "module global conflicts with type %s", x.Name)
			}
			if x.Type == "void" {
				return diag(x.At(), "invalid module global type void")
			}
			if x.Value == nil {
				x.Value = moduleGlobalDefault(x)
				if x.Value == nil {
					return diag(x.At(), "module global %s requires an initializer for type %s", x.Name, x.Type)
				}
			}
			if err := c.stmts([]Stmt{x}); err != nil {
				return err
			}
			sym, _ := c.findSymbol(x.Name)
			x.Type = c.types.spelling(sym.typ)
			if fixedSource(x.Type) {
				return diag(x.At(), "fixed-width integer module globals are not supported in this preview")
			}
			if x.Type == "void" || x.Type == "function" || !c.knownType(x.Type) {
				return diag(x.At(), "invalid module global type %s", x.Type)
			}
			p.Stmts[i] = x
			globals[sym.id] = moduleGlobal{slot: len(globals), typ: x.Type}
		}
	}
	for _, s := range p.Stmts {
		switch x := s.(type) {
		case FnDecl:
			if e := c.function(x); e != nil {
				return e
			}
		case ClassDecl:
			if x.Flavor == "interface" {
				continue
			}
			c.currentClass = x.Name
			for _, m := range x.Methods {
				if e := c.function(m.Fn); e != nil {
					return e
				}
			}
			c.currentClass = ""
		}
	}
	c.ret = "void"
	c.push()
	defer c.pop()
	for i, stmt := range p.Stmts {
		switch stmt.(type) {
		case FnDecl, StructDecl, ClassDecl:
		default:
			if x, ok := stmt.(VarDecl); ok && isModuleGlobal(x) {
				continue
			}
			if err := c.stmts(p.Stmts[i : i+1]); err != nil {
				return err
			}
		}
	}
	if c.resolvedCallable {
		if err := lowerSourceSugar(p); err != nil {
			return err
		}
	}
	if len(globals) != 0 {
		lowerModuleGlobals(p, globals)
		return Check(p)
	}
	p.checkedTypes = &c.types
	return nil
}
func (c *checker) push() { c.vars = append(c.vars, map[string]sourceSymbol{}) }
func (c *checker) pop()  { c.vars = c.vars[:len(c.vars)-1] }
func (c *checker) declare(n, t string, p Pos, mutable bool) error {
	m := c.vars[len(c.vars)-1]
	if _, ok := m[n]; ok {
		return diag(p, "'%s' is already declared in this scope", n)
	}
	c.nextSymbol++
	m[n] = sourceSymbol{c.nextSymbol, c.types.intern(t), mutable}
	return nil
}
func (c *checker) findSymbol(n string) (sourceSymbol, bool) {
	for i := len(c.vars) - 1; i >= 0; i-- {
		if sym, ok := c.vars[i][n]; ok {
			return sym, true
		}
	}
	return sourceSymbol{}, false
}
func (c *checker) find(n string) (string, bool) {
	sym, ok := c.findSymbol(n)
	return c.types.spelling(sym.typ), ok
}
func (c *checker) function(f FnDecl) error {
	old := c.currentFunction
	c.currentFunction = f.Name
	defer func() { c.currentFunction = old }()
	if strings.HasPrefix(f.Name, "__tj_local_constraint_") {
		if c.classes[f.Ret].Flavor != "interface" {
			return diag(f.At(), "generic constraint must name an interface: %s", f.Ret)
		}
		if len(f.Params) != 1 || !c.assignable(f.Ret, f.Params[0].Type) {
			return diag(f.At(), "generic argument does not satisfy interface constraint %s", f.Ret)
		}
	}
	if f.Ret != "Self" && !c.knownType(f.Ret) {
		return diag(f.At(), "unknown return type %s", f.Ret)
	}
	c.ret = f.Ret
	c.push()
	defer c.pop()
	for _, p := range f.Params {
		if p.Type != "Self" && (p.Type == "void" || !c.knownType(p.Type)) {
			return diag(f.At(), "unknown parameter type '%s'", p.Type)
		}
		if p.Default != nil {
			t, e := c.expr(p.Default)
			if e != nil {
				return e
			}
			if !c.assignable(p.Type, t) {
				return diag(f.At(), "default argument type mismatch for %s", p.Name)
			}
		}
		if e := c.declare(p.Name, p.Type, f.At(), false); e != nil {
			return e
		}
		recordSymbol(p.Binding, c.nextSymbol)
	}
	if err := c.stmts(f.Body); err != nil {
		return err
	}
	if f.Ret != "void" && !definitelyReturns(f.Body) {
		return diag(f.At(), "function %s may exit without returning %s", f.Name, f.Ret)
	}
	return nil
}

// Conservative normal-completion analysis. Loops are not assumed to terminate or return.
func definitelyReturns(ss []Stmt) bool {
	for _, s := range ss {
		switch x := s.(type) {
		case Return, Throw:
			return true
		case MatchStmt:
			all := len(x.Arms) > 0
			for _, a := range x.Arms {
				all = all && definitelyReturns(a.Body)
			}
			if all {
				return true
			}
		case If:
			if l, ok := x.Cond.(Lit); ok {
				if v, ok := l.V.(bool); ok {
					if v && definitelyReturns(x.Then) || !v && definitelyReturns(x.Else) {
						return true
					}
				}
			}
			if definitelyReturns(x.Then) && definitelyReturns(x.Else) {
				return true
			}
		case TryCatch:
			if definitelyReturns(x.Body) && definitelyReturns(x.Handler) {
				return true
			}
		}
	}
	return false
}
func (c *checker) knownType(t string) bool {
	return c.types.known(c.types.intern(t), c.structs)
}
func (c *checker) stmts(ss []Stmt) error {
	for i, s := range ss {
		switch x := s.(type) {
		case MatchStmt:
			lowered, err := c.checkMatch(x)
			if err != nil {
				return err
			}
			ss[i] = lowered
		case VarDecl:
			t := ""
			var e error
			if x.Value != nil {
				t, e = c.expr(x.Value)
				if e != nil {
					return e
				}
			}
			if x.Type != "" {
				if !c.knownType(x.Type) {
					return diag(x.At(), "unknown type '%s'", x.Type)
				}
				if t != "" && !c.assignableExpr(x.Type, t, x.Value) {
					if strings.HasPrefix(x.Name, "__tj_local_range_start_") {
						return diag(x.At(), "range start bound must be int or int64")
					}
					if strings.HasPrefix(x.Name, "__tj_local_range_end_") {
						return diag(x.At(), "range end bound must be int or int64")
					}
					return diag(x.At(), "cannot initialize %s variable '%s' with %s", x.Type, x.Name, t)
				}
				t = x.Type
			}
			if t == "" {
				return diag(x.At(), "variable '%s' needs a type or initializer", x.Name)
			}
			if e = c.declare(x.Name, t, x.At(), x.Mutable); e != nil {
				return e
			}
			recordSymbol(x.Binding, c.nextSymbol)
		case Assign:
			if n, ok := x.Target.(Name); ok {
				lt, found := c.find(n.S)
				if x.Op == ":=" {
					rt, er := c.expr(x.Value)
					if er != nil {
						return er
					}
					if e := c.declare(n.S, rt, x.At(), true); e != nil {
						return e
					}
					recordSymbol(n.Binding, c.nextSymbol)
					continue
				}
				if !found {
					return diag(x.At(), "assignment to undefined variable '%s'", n.S)
				}
				sym, _ := c.findSymbol(n.S)
				recordSymbol(n.Binding, sym.id)
				if !sym.mutable {
					return diag(x.At(), "cannot assign to immutable binding %s", n.S)
				}
				rt, e := c.expr(x.Value)
				if e != nil {
					return e
				}
				if !(x.Op == "=" && c.assignableExpr(lt, rt, x.Value)) && !c.assignmentCompatible(x.Op, lt, rt) {
					if isBitwiseAssignment(x.Op) {
						return bitwiseTypeError(x.At(), x.Op, lt, rt)
					}
					return diag(x.At(), "type mismatch: cannot assign %s to %s variable '%s'", rt, lt, n.S)
				}
			} else {
				rt, e := c.expr(x.Value)
				if e != nil {
					return e
				}
				switch target := x.Target.(type) {
				case Index:
					containerType, er := c.expr(target.X)
					if er != nil {
						return er
					}
					indexType, er := c.expr(target.I)
					if er != nil {
						return er
					}
					node := c.types.node(c.types.intern(containerType))
					element := c.types.spelling(node.Element)
					if node.Kind == sourceArray {
						if indexType != "int" || (!(x.Op == "=" && c.assignableExpr(element, rt, x.Value)) && !c.assignmentCompatible(x.Op, element, rt)) {
							if indexType == "int" && isBitwiseAssignment(x.Op) {
								return bitwiseTypeError(x.At(), x.Op, element, rt)
							}
							return diag(x.At(), "invalid array element assignment")
						}
					} else if node.Kind == sourceMap {
						key := c.types.spelling(node.Key)
						if !compatible(key, indexType) || (!(x.Op == "=" && c.assignableExpr(element, rt, x.Value)) && !c.assignmentCompatible(x.Op, element, rt)) {
							if compatible(key, indexType) && isBitwiseAssignment(x.Op) {
								return bitwiseTypeError(x.At(), x.Op, element, rt)
							}
							return diag(x.At(), "invalid map element assignment")
						}
						if target.WidenKey != nil {
							*target.WidenKey = key == "float64" && indexType == "int"
						}
					} else {
						return diag(x.At(), "indexed assignment requires array or map")
					}
				case Field:
					baseType, er := c.expr(target.X)
					if er != nil {
						return er
					}
					if er := c.fieldAccess(baseType, target.N, x.At()); er != nil {
						return er
					}
					fields, ok := c.structs[baseType]
					if !ok {
						return diag(x.At(), "field assignment requires a struct, got %s", baseType)
					}
					fieldType, ok := fields[target.N]
					if !ok || (!(x.Op == "=" && c.assignableExpr(fieldType, rt, x.Value)) && !c.assignmentCompatible(x.Op, fieldType, rt)) {
						if ok && isBitwiseAssignment(x.Op) {
							return bitwiseTypeError(x.At(), x.Op, fieldType, rt)
						}
						return diag(x.At(), "invalid assignment to field %s.%s", baseType, target.N)
					}
				default:
					return diag(x.At(), "invalid assignment target")
				}
			}
		case ExprStmt:
			if _, e := c.expr(x.X); e != nil {
				return e
			}
		case If:
			t, e := c.expr(x.Cond)
			if e != nil {
				return e
			}
			if t != "bool" {
				return diag(x.At(), "if condition must be bool, got %s", t)
			}
			c.push()
			e = c.stmts(x.Then)
			c.pop()
			if e != nil {
				return e
			}
			c.push()
			e = c.stmts(x.Else)
			c.pop()
			if e != nil {
				return e
			}
		case While:
			t, e := c.expr(x.Cond)
			if e != nil {
				return e
			}
			if t != "bool" {
				return diag(x.At(), "while condition must be bool, got %s", t)
			}
			c.loops++
			c.push()
			e = c.stmts(x.Body)
			c.pop()
			c.loops--
			if e != nil {
				return e
			}
		case For:
			c.push()
			if x.Init != nil {
				if e := c.stmts([]Stmt{x.Init}); e != nil {
					return e
				}
			}
			t, e := c.expr(x.Cond)
			if e != nil {
				return e
			}
			if t != "bool" {
				return diag(x.At(), "for condition must be bool, got %s", t)
			}
			c.loops++
			if e = c.stmts(x.Body); e != nil {
				return e
			}
			if x.Post != nil {
				if e = c.stmts([]Stmt{x.Post}); e != nil {
					return e
				}
			}
			c.loops--
			c.pop()
		case Return:
			if x.X == nil {
				if c.ret != "void" {
					return diag(x.At(), "function must return %s", c.ret)
				}
			} else {
				t, e := c.expr(x.X)
				if e != nil {
					return e
				}
				if c.ret == "void" {
					return diag(x.At(), "void function cannot return a value")
				}
				if !c.assignableExpr(c.ret, t, x.X) {
					return diag(x.At(), "return type mismatch: expected %s, got %s", c.ret, t)
				}
			}
		case Throw:
			if got, e := c.expr(x.Value); e != nil {
				return e
			} else if fixedSource(got) {
				return diag(x.At(), "fixed-width integer throw values are not supported in this preview")
			}
		case TryCatch:
			c.push()
			e := c.stmts(x.Body)
			c.pop()
			if e != nil {
				return e
			}
			c.push()
			if e = c.declare(x.Name, "any", x.At(), false); e == nil {
				recordSymbol(x.Binding, c.nextSymbol)
				e = c.stmts(x.Handler)
			}
			c.pop()
			if e != nil {
				return e
			}
		case Flow:
			if c.loops == 0 {
				return diag(x.At(), "%s can only be used inside a loop", x.Kind)
			}
		}
	}
	return nil
}
func compatible(want, got string) bool {
	if fixedSource(want) || fixedSource(got) {
		return want == got
	}
	return want == got || want == "any" || want == "float64" && got == "int" || want == "int64" && got == "int"
}
func (c *checker) expr(e Expr) (string, error) {
	switch x := e.(type) {
	case Lit:
		switch x.V.(type) {
		case int64:
			return "int", nil
		case float64:
			return "float64", nil
		case bool:
			return "bool", nil
		case string:
			return "string", nil
		}
	case Name:
		sym, ok := c.findSymbol(x.S)
		if ok {
			recordSymbol(x.Binding, sym.id)
			return c.types.spelling(sym.typ), nil
		}
		if _, ok := c.funcs[x.S]; ok {
			return "function", nil
		}
		return "", diag(x.At(), "undefined variable '%s'", x.S)
	case Unary:
		t, er := c.expr(x.X)
		if er != nil {
			return "", er
		}
		if x.Op == numericMapKeyCast {
			return "float64", nil
		}
		if fixedSource(t) && (x.Op == "~" || x.Op == "-" || x.Op == "+") {
			return t, nil
		}
		if x.Op == "~" {
			if t != "int" && t != "int64" {
				return "", diag(x.At(), "operator ~ requires int or int64 operand, got %s", t)
			}
			return "int", nil
		}
		if x.Op == "!" && t != "bool" {
			return "", diag(x.At(), "operator ! requires bool, got %s", t)
		}
		if x.Op == "-" && t != "int" && t != "float64" {
			return "", diag(x.At(), "unary - requires a number, got %s", t)
		}
		return t, nil
	case Binary:
		a, er := c.expr(x.L)
		if er != nil {
			return "", er
		}
		b, er := c.expr(x.R)
		if er != nil {
			return "", er
		}
		if fixedSource(a) || fixedSource(b) {
			if result, ok := fixedResult(x.Op, a, b); ok {
				return result, nil
			}
			return "", diag(x.At(), "operator %s requires matching fixed-width integer types (shift count must be int), got %s and %s", x.Op, a, b)
		}
		if isBitwiseBinary(x.Op) {
			if (a != "int" && a != "int64") || (b != "int" && b != "int64") {
				return "", bitwiseTypeError(x.At(), x.Op, a, b)
			}
			return "int", nil
		}
		if x.Op == "&&" || x.Op == "||" {
			if a != "bool" || b != "bool" {
				return "", diag(x.At(), "operator %s requires bool operands, got %s and %s", x.Op, a, b)
			}
			return "bool", nil
		}
		if x.Op == "==" || x.Op == "!=" || x.Op == "<" || x.Op == "<=" || x.Op == ">" || x.Op == ">=" {
			if !compatible(a, b) && !compatible(b, a) {
				return "", diag(x.At(), "cannot compare %s with %s", a, b)
			}
			return "bool", nil
		}
		if x.Op == "+" && a == "string" && b == "string" {
			return "string", nil
		}
		if (a != "int" && a != "float64") || (b != "int" && b != "float64") {
			return "", diag(x.At(), "operator %s requires numeric operands, got %s and %s", x.Op, a, b)
		}
		if a == "float64" || b == "float64" {
			return "float64", nil
		}
		return "int", nil
	case Array:
		if x.Type != "" {
			if !c.knownType(x.Type) {
				return "", diag(x.At(), "unknown array type %s", x.Type)
			}
			for _, item := range x.Items {
				got, er := c.expr(item)
				if er != nil {
					return "", er
				}
				if !c.assignableExpr(x.Type[2:], got, item) {
					return "", diag(item.At(), "typed array element mismatch: expected %s, got %s", x.Type[2:], got)
				}
			}
			return x.Type, nil
		}
		if len(x.Items) == 0 {
			return "[]any", nil
		}
		t, er := c.expr(x.Items[0])
		if er != nil {
			return "", er
		}
		if fixedSource(t) {
			return "", diag(x.At(), "fixed-width integer array elements are not supported in this preview")
		}
		for _, v := range x.Items[1:] {
			u, er := c.expr(v)
			if er != nil {
				return "", er
			}
			if !compatible(t, u) {
				return "", diag(v.At(), "list elements must have one type; found %s and %s", t, u)
			}
		}
		return "[]" + t, nil
	case MapLit:
		if len(x.Keys) == 0 {
			return "map[any]any", nil
		}
		k, er := c.expr(x.Keys[0])
		if er != nil {
			return "", er
		}
		v, er := c.expr(x.Vals[0])
		if er != nil {
			return "", er
		}
		if fixedSource(k) || fixedSource(v) {
			return "", diag(x.At(), "fixed-width integer map entries are not supported in this preview")
		}
		for i := 1; i < len(x.Keys); i++ {
			kk, er := c.expr(x.Keys[i])
			if er != nil {
				return "", er
			}
			vv, er := c.expr(x.Vals[i])
			if er != nil {
				return "", er
			}
			if fixedSource(kk) || fixedSource(vv) {
				return "", diag(x.At(), "fixed-width integer map entries are not supported in this preview")
			}
			if !compatible(k, kk) {
				return "", diag(x.At(), "map entries must use consistent key types")
			}
			x.Keys[i] = widenMapKey(x.Keys[i], k, kk)
			if !compatible(v, vv) {
				v = "any"
			}
		}
		return "map[" + k + "]" + v, nil
	case StructLit:
		if c.classes[x.Type].Flavor == "interface" {
			return "", diag(x.At(), "cannot instantiate interface %s", x.Type)
		}
		fields, ok := c.structs[x.Type]
		if !ok {
			return "", diag(x.At(), "unknown struct type '%s'", x.Type)
		}
		for n, v := range x.Fields {
			ty, ok := fields[n]
			if !ok {
				return "", diag(v.At(), "struct %s has no field '%s'", x.Type, n)
			}
			got, er := c.expr(v)
			if er != nil {
				return "", er
			}
			if !c.assignableExpr(ty, got, v) {
				return "", diag(v.At(), "field %s.%s expects %s, got %s", x.Type, n, ty, got)
			}
		}
		for n := range fields {
			if _, ok := x.Fields[n]; !ok {
				return "", diag(x.At(), "missing field '%s' in %s literal", n, x.Type)
			}
		}
		return x.Type, nil
	case Index:
		t, er := c.expr(x.X)
		if er != nil {
			return "", er
		}
		i, er := c.expr(x.I)
		if er != nil {
			return "", er
		}
		shape := c.types.node(c.types.intern(t))
		if shape.Kind == sourceArray {
			if i != "int" {
				return "", diag(x.At(), "list index must be int, got %s", i)
			}
			return c.types.spelling(shape.Element), nil
		}
		if t == "bytes" || t == "bytearray" {
			if i != "int" {
				return "", diag(x.At(), "bytes index must be int")
			}
			return "int", nil
		}
		if t == "string" {
			if i != "int" {
				return "", diag(x.At(), "string index must be int")
			}
			return "string", nil
		}
		if shape.Kind == sourceMap {
			keyType := c.types.spelling(shape.Key)
			if !compatible(keyType, i) {
				return "", diag(x.At(), "map index must be %s, got %s", keyType, i)
			}
			if x.WidenKey != nil {
				*x.WidenKey = keyType == "float64" && i == "int"
			}
			return c.types.spelling(shape.Element), nil
		}
		if t == "any" {
			return "any", nil
		}
		return "", diag(x.At(), "cannot index value of type %s", t)
	case Field:
		t, er := c.expr(x.X)
		if er != nil {
			return "", er
		}
		fields, ok := c.structs[t]
		if !ok {
			return "", diag(x.At(), "field access requires a struct, got %s", t)
		}
		v, ok := fields[x.N]
		if !ok {
			return "", diag(x.At(), "struct %s has no field '%s'", t, x.N)
		}
		if er := c.fieldAccess(t, x.N, x.At()); er != nil {
			return "", er
		}
		return v, nil
	case Call:
		// Resolve callable values after lexical name and type resolution, not by
		// guessing source tokens. Real named functions and methods keep priority.
		if x.Resolved != nil {
			var candidate bool
			switch f := x.F.(type) {
			case Name:
				_, candidate = c.find(f.S)
			case Field:
				if !superReceiver(f.X) {
					if rt, err := c.expr(f.X); err == nil {
						_, candidate = c.structs[rt][f.N]
						if _, _, method := c.classMethod(rt, f.N); method {
							candidate = false
						}
					}
				}
			default:
				candidate = true
			}
			if candidate {
				typ, err := c.expr(x.F)
				if err != nil {
					return "", err
				}
				if callableNominalType(typ) {
					field := Field{x.base, x.F, "call"}
					*x.Resolved = field
					c.resolvedCallable = true
					x.F = field
				} else if _, name := x.F.(Name); name {
					return "", diag(x.At(), "local value of type %s is not callable", typ)
				}
			}
		}
		// Native string instance methods. The receiver is type-checked separately
		// and is passed as the first runtime argument by both backends.
		if f, ok := x.F.(Field); ok {
			recvType, recvErr := c.expr(f.X)
			if recvErr == nil {
				if strings.HasPrefix(recvType, "[]") && (f.N == "pop" || f.N == "removeAt") {
					expected := 0
					if f.N == "removeAt" {
						expected = 1
					}
					if len(x.Args) != expected {
						return "", diag(x.At(), "%s argument count mismatch", f.N)
					}
					if expected == 1 {
						t, err := c.expr(x.Args[0])
						if err != nil {
							return "", err
						}
						if c.types.intern(t) != c.types.intern("int") {
							return "", diag(x.At(), "array index must be int")
						}
					}
					return recvType[2:], nil
				}
				if m, ok := lookupBinaryMethod(recvType, f.N); ok {
					if len(x.Args) != len(m.args) {
						return "", diag(x.At(), "wrong argument count for %s.%s", recvType, f.N)
					}
					for i, a := range x.Args {
						t, e := c.expr(a)
						if e != nil {
							return "", e
						}
						if t != m.args[i] && !(m.args[i] == "binary" && (t == "bytes" || t == "bytearray")) {
							return "", diag(a.At(), "wrong argument type for %s.%s", recvType, f.N)
						}
					}
					return m.ret, nil
				}
			}
			if b, ok := f.X.(Name); ok && b.S == "bytes" && f.N == "fromhex" {
				if len(x.Args) != 1 {
					return "", diag(x.At(), "bytes.fromhex expects one string")
				}
				t, e := c.expr(x.Args[0])
				if e != nil {
					return "", e
				}
				if t != "string" {
					return "", diag(x.At(), "bytes.fromhex expects string")
				}
				return "bytes", nil
			}
			if recvErr == nil && recvType == "string" {
				return "", diag(x.At(), "string has no method '%s'", f.N)
			}
		}
		n, ok := x.F.(Name)
		fname := ""
		if ok {
			fname = n.S
		}
		if f, yes := x.F.(Field); yes {
			if b, isName := f.X.(Name); isName {
				fname = b.S + "." + f.N
			}
		}
		if f, yes := x.F.(Field); yes {
			class := ""
			classOnly := false
			if superReceiver(f.X) {
				cl, ok := c.classes[c.currentClass]
				_, hasSelf := c.find("self")
				if !ok || !hasSelf || cl.Parent == "" {
					return "", diag(x.At(), "super requires an instance method with a parent class")
				}
				class = cl.Parent
			} else if n, ok := f.X.(Name); ok {
				if _, local := c.find(n.S); !local {
					if _, ok := c.classes[n.S]; ok {
						class = n.S
						classOnly = true
					}
				}
			}
			if class == "" {
				if t, e := c.expr(f.X); e == nil {
					if _, ok := c.classes[t]; ok {
						class = t
					}
				}
			}
			if class != "" {
				owner, m, ok := c.classMethod(class, f.N)
				if !ok {
					return "", diag(x.At(), "class %s has no method %s", class, f.N)
				}
				if m.Static != classOnly {
					return "", diag(x.At(), "static methods require class receiver; instance methods require instance receiver")
				}
				if m.Visibility == "private" && c.currentClass != owner {
					return "", diag(x.At(), "method %s.%s is private", owner, f.N)
				}
				if m.Visibility == "protected" && !c.isSubclass(c.currentClass, owner) {
					return "", diag(x.At(), "method %s.%s is protected", owner, f.N)
				}
				offset := 1
				if m.Static {
					offset = 0
				}
				if len(x.Args) != len(m.Fn.Params)-offset {
					return "", diag(x.At(), "wrong argument count for %s.%s", class, f.N)
				}
				for i, a := range x.Args {
					t, e := c.expr(a)
					if e != nil {
						return "", e
					}
					if !c.assignableExpr(m.Fn.Params[i+offset].Type, t, a) {
						return "", diag(a.At(), "argument type mismatch for %s.%s", class, f.N)
					}
				}
				return m.Fn.Ret, nil
			}
		}
		if fname == "" {
			return "", diag(x.At(), "call target must be a function name")
		}
		if fixedSource(fname) || ((fname == "int" || fname == "int64") && len(x.Args) == 1) {
			if len(x.Args) != 1 {
				return "", diag(x.At(), "%s conversion expects one integer", fname)
			}
			t, e := c.expr(x.Args[0])
			if e != nil {
				return "", e
			}
			if !integerSource(t) {
				return "", diag(x.At(), "%s conversion requires an integer, got %s", fname, t)
			}
			if fname == "int64" {
				fname = "int"
			}
			return fname, nil
		}
		if compilerInternalName(fname) && knob.CompilerInternals.Get() != "1" && !trustedGlobalHelper(c.currentFunction, fname) {
			return "", diag(x.At(), "%s is a compiler-internal operation (TJ_COMPILER_INTERNALS=1 required)", fname)
		}
		if cl, ok := c.classes[fname]; ok { // class constructor; init parameters follow self
			if cl.Flavor == "interface" {
				return "", diag(x.At(), "cannot instantiate interface %s", fname)
			}
			init, has := c.funcs[fname+".init"]
			want := 0
			if has && len(init.params) > 0 {
				want = len(init.params) - 1
			}
			if len(x.Args) != want {
				return "", diag(x.At(), "constructor %s expects %d arguments, got %d", fname, want, len(x.Args))
			}
			if has {
				for i, a := range x.Args {
					got, er := c.expr(a)
					if er != nil {
						return "", er
					}
					if !c.assignableExpr(c.types.spelling(init.params[i+1]), got, a) {
						return "", diag(a.At(), "constructor argument type mismatch")
					}
				}
			}
			_ = cl
			return fname, nil
		}
		if collectionCallName(fname) {
			if f, ok := c.funcs[fname]; ok {
				return c.checkNamedCall(x, fname, f)
			}
		}
		if fname == "iterationSequence" {
			if len(x.Args) != 1 {
				return "", diag(x.At(), "iterationSequence expects one value")
			}
			typ, err := c.expr(x.Args[0])
			if err != nil {
				return "", err
			}
			if i := strings.Index(typ, "]"); strings.HasPrefix(typ, "map[") && i >= 0 {
				return "[]" + typ[4:i], nil
			}
			if typ == "string" {
				return "[]string", nil
			}
			if strings.HasPrefix(typ, "[]") || typ == "bytes" || typ == "bytearray" {
				return typ, nil
			}
			return "", diag(x.At(), "iteration requires a map or sequence")
		}
		if fname == "mapKeys" {
			if len(x.Args) != 1 {
				return "", diag(x.At(), "mapKeys expects one map")
			}
			m, err := c.expr(x.Args[0])
			if err != nil {
				return "", err
			}
			end := strings.Index(m, "]")
			if !strings.HasPrefix(m, "map[") || end < 0 {
				return "", diag(x.At(), "mapKeys requires a map")
			}
			return "[]" + m[4:end], nil
		}
		if fname == "mapHas" || fname == "mapGet" || fname == "mapDelete" {
			n := 2
			if fname == "mapGet" {
				n = 3
			}
			if len(x.Args) != n {
				return "", diag(x.At(), "%s expects %d arguments", fname, n)
			}
			m, er := c.expr(x.Args[0])
			if er != nil {
				return "", er
			}
			end := strings.Index(m, "]")
			if !stringsHasPrefix(m, "map[") || end < 0 {
				return "", diag(x.At(), "%s requires a map", fname)
			}
			k, er := c.expr(x.Args[1])
			if er != nil {
				return "", er
			}
			if !c.assignable(m[4:end], k) {
				return "", diag(x.At(), "map key type mismatch")
			}
			x.Args[1] = widenMapKey(x.Args[1], m[4:end], k)
			if fname != "mapGet" {
				return "bool", nil
			}
			d, er := c.expr(x.Args[2])
			if er != nil {
				return "", er
			}
			if !c.assignableExpr(m[end+1:], d, x.Args[2]) {
				return "", diag(x.At(), "map default type mismatch")
			}
			return m[end+1:], nil
		}
		if fname == "isType" || fname == "asType" {
			if len(x.Args) != 2 {
				return "", diag(x.At(), "%s expects a value and concrete type literal", fname)
			}
			if got, er := c.expr(x.Args[0]); er != nil {
				return "", er
			} else if fixedSource(got) {
				return "", diag(x.At(), "fixed-width integer values do not support dynamic casts in this preview")
			}
			typ, ok := concreteTypeLiteral(x.Args[1])
			if !ok {
				return "", diag(x.At(), "concrete type literal required")
			}
			valid := typ == "int" || typ == "float64" || typ == "bool" || typ == "string" || typ == "bytes" || typ == "bytearray" || typ == "Task" || typ == "Error"
			if _, ok := c.structs[typ]; ok {
				valid = true
			}
			if cl, ok := c.classes[typ]; ok {
				valid = cl.Flavor == "class"
			}
			if !valid {
				return "", diag(x.At(), "unsupported dynamic cast target %s", typ)
			}
			if fname == "isType" {
				return "bool", nil
			}
			return typ, nil
		}
		if fname == "sequenceLen" {
			if len(x.Args) != 1 {
				return "", diag(x.At(), "sequenceLen expects one sequence")
			}
			typ, er := c.expr(x.Args[0])
			if er != nil {
				return "", er
			}
			if !strings.HasPrefix(typ, "[]") && typ != "string" && typ != "bytes" && typ != "bytearray" {
				return "", diag(x.At(), "sequence required")
			}
			return "int", nil
		}
		if fname == "pop" || fname == "removeAt" {
			n := 1
			if fname == "removeAt" {
				n = 2
			}
			if len(x.Args) != n {
				return "", diag(x.At(), "%s expects %d arguments", fname, n)
			}
			t, err := c.expr(x.Args[0])
			if err != nil {
				return "", err
			}
			if !strings.HasPrefix(t, "[]") {
				return "", diag(x.At(), "%s requires an array", fname)
			}
			if n == 2 {
				index, err := c.expr(x.Args[1])
				if err != nil {
					return "", err
				}
				if c.types.intern(index) != c.types.intern("int") {
					return "", diag(x.At(), "array index must be int")
				}
			}
			return t[2:], nil
		}
		if spec, ok := fixedBuiltins[fname]; ok {
			if len(x.Args) != len(spec.params) {
				return "", diag(x.At(), "%s expects %d arguments", fname, len(spec.params))
			}
			for i, arg := range x.Args {
				got, e := c.expr(arg)
				if e != nil {
					return "", e
				}
				if fname == "toString" && fixedSource(got) {
					continue
				}
				if spec.strict && !builtinStrictMatch(spec.params[i], got) || !spec.strict && !c.assignableExpr(spec.params[i], got, arg) {
					return "", diag(x.At(), "%s argument %d must be %s", fname, i+1, spec.params[i])
				}
			}
			return spec.ret, nil
		}
		switch fname {
		case "ffiHandler":
			if len(x.Args) != 1 {
				return "", diag(x.At(), "ffiHandler expects a named fn(values: []any) -> any")
			}
			target, ok := x.Args[0].(Name)
			if !ok {
				return "", diag(x.At(), "ffiHandler requires a named function")
			}
			sig, ok := c.funcs[target.S]
			if !ok || len(sig.params) != 1 || c.types.spelling(sig.params[0]) != "[]any" || c.types.spelling(sig.ret) != "any" {
				return "", diag(x.At(), "ffiHandler requires fn(values: []any) -> any")
			}
			return "any", nil
		case "spawn":
			if len(x.Args) != 2 {
				return "", diag(x.At(), "spawn expects (named worker, argument)")
			}
			n, ok := x.Args[0].(Name)
			if !ok {
				return "", diag(x.At(), "spawn requires a named function")
			}
			sig, ok := c.funcs[n.S]
			if !ok || len(sig.params) != 1 || c.types.spelling(sig.ret) != "int" || n.S == "main" {
				return "", diag(x.At(), "spawn worker must accept one argument and return int")
			}
			got, e := c.expr(x.Args[1])
			if e != nil {
				return "", e
			}
			if fixedSource(got) || !c.assignable(c.types.spelling(sig.params[0]), got) {
				return "", diag(x.At(), "spawn argument type mismatch: expected %s, got %s", c.types.spelling(sig.params[0]), got)
			}
			return "Task", nil
		case "printError":
			for _, a := range x.Args {
				if _, er := c.expr(a); er != nil {
					return "", er
				}
			}
			return "void", nil
		case "bytearray":
			if len(x.Args) > 1 {
				return "", diag(x.At(), "bytearray expects zero or one integer")
			}
			if len(x.Args) == 1 {
				t, e := c.expr(x.Args[0])
				if e != nil {
					return "", e
				}
				if t != "int" {
					return "", diag(x.At(), "bytearray expects integer size")
				}
			}
			return "bytearray", nil
		}
		if fname == "print" || fname == "println" {
			for _, a := range x.Args {
				if _, er := c.expr(a); er != nil {
					return "", er
				}
			}
			return "void", nil
		}
		if fname == "push" {
			if len(x.Args) != 2 {
				return "", diag(x.At(), "push expects two arguments")
			}
			arrayType, er := c.expr(x.Args[0])
			if er != nil {
				return "", er
			}
			valueType, er := c.expr(x.Args[1])
			if er != nil {
				return "", er
			}
			if !stringsHasPrefix(arrayType, "[]") || !c.assignableExpr(arrayType[2:], valueType, x.Args[1]) {
				return "", diag(x.At(), "push expects an array and a compatible element")
			}
			return "void", nil
		}
		f, ok := c.funcs[fname]
		if !ok {
			return "", diag(x.At(), "unknown function '%s'", n.S)
		}
		return c.checkNamedCall(x, fname, f)
	}
	return "any", nil
}

// User declarations with the collection intrinsic names take precedence.
func collectionCallName(name string) bool {
	return name == "pop" || name == "removeAt" || name == "mapDelete"
}

func (c *checker) checkNamedCall(x Call, fname string, f signature) (string, error) {
	implicit := 0
	if len(x.Args)+implicit != len(f.params) {
		return "", diag(x.At(), "function '%s' expects %d arguments, got %d", fname, len(f.params)-implicit, len(x.Args))
	}
	for i, a := range x.Args {
		t, er := c.expr(a)
		if er != nil {
			return "", er
		}
		if !c.assignableExpr(c.types.spelling(f.params[i+implicit]), t, a) {
			return "", diag(a.At(), "argument %d of %s expects %s, got %s", i+1, fname, c.types.spelling(f.params[i+implicit]), t)
		}
	}
	return c.types.spelling(f.ret), nil
}
func stringsHasPrefix(s, p string) bool { return len(s) >= len(p) && s[:len(p)] == p }

func builtinStrictMatch(want, got string) bool {
	if want == "any" {
		return !fixedSource(got)
	}
	for _, choice := range strings.Split(want, "|") {
		if got == choice {
			return true
		}
	}
	return false
}
