package tj

import (
	"fmt"
	"strings"
)

// Mutable module globals use a compiler-owned nominal cell preserving
// static element and field types.
type moduleGlobal struct {
	slot int
	typ  string
}

func isModuleGlobal(x VarDecl) bool { return x.Mutable }

func moduleGlobalDefault(x VarDecl) Expr {
	switch x.Type {
	case "int", "int64":
		return Lit{x.base, int64(0)}
	case "float", "float64":
		return Lit{x.base, float64(0)}
	case "bool":
		return Lit{x.base, false}
	case "string":
		return Lit{x.base, ""}
	case "bytearray":
		return globalCall(x.base, "bytearray")
	case "bytes":
		return Call{x.base, Field{x.base, Lit{x.base, ""}, "encode"}, nil, nil}
	}
	if strings.HasPrefix(x.Type, "[]") {
		return Array{base: x.base, Type: x.Type}
	}
	if strings.HasPrefix(x.Type, "map[") {
		return MapLit{base: x.base}
	}
	return nil
}
func globalHelper(kind string, slot int) string {
	return fmt.Sprintf("__tj_local_global_%s_%d", kind, slot)
}
func trustedGlobalHelper(fn, builtin string) bool {
	return (strings.HasPrefix(fn, "__tj_local_global_get_") && builtin == "compilerModuleGlobalRead") ||
		(strings.HasPrefix(fn, "__tj_local_global_set_") && builtin == "compilerModuleGlobalWrite") ||
		(strings.HasPrefix(fn, "__tj_local_global_init_") && builtin == "compilerModuleGlobalInit")
}
func globalCall(b base, name string, args ...Expr) Call {
	return Call{b, Name{b, name, new(int)}, args, nil}
}
func globalBinding(n Name, globals map[int]moduleGlobal) (moduleGlobal, bool) {
	if n.Binding == nil {
		return moduleGlobal{}, false
	}
	g, ok := globals[*n.Binding]
	return g, ok
}
func lowerModuleGlobals(p *Program, globals map[int]moduleGlobal) {
	var expr func(Expr) Expr
	expr = func(e Expr) Expr {
		switch x := e.(type) {
		case Name:
			if g, ok := globalBinding(x, globals); ok {
				return globalCall(x.base, globalHelper("get", g.slot))
			}
		case Unary:
			x.X = expr(x.X)
			return x
		case Binary:
			x.L = expr(x.L)
			x.R = expr(x.R)
			return x
		case Call:
			x.F = expr(x.F)
			for i := range x.Args {
				x.Args[i] = expr(x.Args[i])
			}
			return x
		case Field:
			x.X = expr(x.X)
			return x
		case Index:
			x.X = expr(x.X)
			x.I = expr(x.I)
			return x
		case Array:
			for i := range x.Items {
				x.Items[i] = expr(x.Items[i])
			}
			return x
		case MapLit:
			for i := range x.Keys {
				x.Keys[i] = expr(x.Keys[i])
				x.Vals[i] = expr(x.Vals[i])
			}
			return x
		case StructLit:
			for k, v := range x.Fields {
				x.Fields[k] = expr(v)
			}
			return x
		}
		return e
	}
	var stmt func(Stmt) Stmt
	block := func(ss []Stmt) []Stmt {
		for i, s := range ss {
			ss[i] = stmt(s)
		}
		return ss
	}
	stmt = func(s Stmt) Stmt {
		switch x := s.(type) {
		case FnDecl:
			x.Body = block(x.Body)
			return x
		case ClassDecl:
			for i := range x.Methods {
				x.Methods[i].Fn.Body = block(x.Methods[i].Fn.Body)
			}
			return x
		case VarDecl:
			x.Value = expr(x.Value)
			return x
		case Assign:
			if n, ok := x.Target.(Name); ok && x.Op != ":=" {
				if g, yes := globalBinding(n, globals); yes {
					v := expr(x.Value)
					if x.Op != "=" {
						v = Binary{x.base, strings.TrimSuffix(x.Op, "="), expr(n), v}
					}
					return ExprStmt{x.base, globalCall(x.base, globalHelper("set", g.slot), v)}
				}
			}
			x.Target = expr(x.Target)
			x.Value = expr(x.Value)
			return x
		case ExprStmt:
			x.X = expr(x.X)
			return x
		case If:
			x.Cond = expr(x.Cond)
			x.Then = block(x.Then)
			x.Else = block(x.Else)
			return x
		case While:
			x.Cond = expr(x.Cond)
			x.Body = block(x.Body)
			return x
		case For:
			x.Init = stmt(x.Init)
			x.Cond = expr(x.Cond)
			x.Post = stmt(x.Post)
			x.Body = block(x.Body)
			return x
		case Return:
			x.X = expr(x.X)
			return x
		case Throw:
			x.Value = expr(x.Value)
			return x
		case TryCatch:
			x.Body = block(x.Body)
			x.Handler = block(x.Handler)
			return x
		}
		return s
	}
	var roots, init, helpers []Stmt
	for _, s := range p.Stmts {
		if x, ok := s.(VarDecl); ok && isModuleGlobal(x) {
			g := globals[*x.Binding]
			b := x.base
			slot := Lit{b, int64(g.slot)}
			init = append(init, ExprStmt{b, globalCall(b, globalHelper("init", g.slot), expr(x.Value))})
			param := Param{Name: "value", Type: g.typ, Binding: new(int)}
			value := Name{b, "value", new(int)}
			cell := globalHelper("cell", g.slot)
			helpers = append(helpers, StructDecl{b, cell, []Param{{Name: "value", Type: g.typ, Binding: new(int)}}})
			read := Field{b, globalCall(b, "asType", globalCall(b, "compilerModuleGlobalRead", slot), Lit{b, cell}), "value"}
			wrapped := StructLit{b, cell, map[string]Expr{"value": value}}
			helpers = append(helpers, FnDecl{b, globalHelper("get", g.slot), nil, g.typ, []Stmt{Return{b, read}}},
				FnDecl{b, globalHelper("set", g.slot), []Param{param}, "void", []Stmt{ExprStmt{b, globalCall(b, "compilerModuleGlobalWrite", slot, wrapped)}}},
				FnDecl{b, globalHelper("init", g.slot), []Param{param}, "void", []Stmt{ExprStmt{b, globalCall(b, "compilerModuleGlobalInit", slot, wrapped)}}})
			continue
		}
		roots = append(roots, stmt(s))
	}
	// Keep initialization separate from the user main function. Entry
	// drivers call this once, so calling main as a normal function cannot
	// accidentally reinitialize slots.
	roots = append(roots, FnDecl{Name: "__tj_local_global_boot", Ret: "void", Body: init})
	p.Stmts = append(roots, helpers...)
}
