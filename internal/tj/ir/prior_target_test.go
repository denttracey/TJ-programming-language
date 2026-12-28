package ir

import "fmt"

type priorConstructionRecord struct {
	Kind                 int
	Fields               []any
	Result, Type, Target string
	Args                 []TargetArg
}

func (r priorConstructionRecord) canonical() canonicalTarget {
	var buffer [8]string
	f := buffer[:len(r.Fields)]
	for i, v := range r.Fields {
		f[i] = fmt.Sprint(v)
	}
	makeRecord := func(k int, a ...string) canonicalTarget { return canonicalTarget{k, a} }
	arr := func(n, t string) string { return "[" + n + " x " + t + "]" }
	root := func(n string) string { return "%sir.root." + n }
	pack := func(n string) string { return "%sir.pack." + n }
	switch r.Kind {
	case -3:
		return makeRecord(canonicalLabel, r.Target)
	case -1:
		a := make([]string, 3, 3+2*len(r.Args))
		a[0], a[1], a[2] = r.Result, r.Type, r.Target
		for _, arg := range r.Args {
			a = append(a, arg.Type, arg.Value)
		}
		return canonicalTarget{canonicalCall, a}
	case -2:
		a := make([]string, 2, 2+2*len(r.Args))
		a[0], a[1] = r.Result, r.Type
		for _, arg := range r.Args {
			a = append(a, arg.Value, arg.Type)
		}
		return canonicalTarget{canonicalPhi, a}
	case 0:
		return makeRecord(canonicalAlloca, f[0], arr(f[1], "i8"))
	case 1:
		return makeRecord(canonicalStringStore, arr(f[0], "i8"), f[1], f[2])
	case 2:
		return makeRecord(canonicalComment, "; TJ structured body")
	case 3:
		return makeRecord(canonicalComment, "; TJ scalar region enter")
	case 4:
		return makeRecord(canonicalAlloca, "%sir.gc.frame", "[3 x ptr]")
	case 5:
		return makeRecord(canonicalAlloca, "%sir.gc.roots", arr(f[0], "ptr"))
	case 6:
		return makeRecord(canonicalStore, arr(f[0], "ptr"), "zeroinitializer", "%sir.gc.roots")
	case 7:
		return makeRecord(canonicalAlloca, f...)
	case 8:
		return makeRecord(canonicalAlloca, pack(f[0]), arr(f[1], "ptr"))
	case 9:
		return makeRecord(canonicalAlloca, f[0], arr(f[1], f[2]))
	case 10:
		return makeRecord(canonicalGEP, f[0], "inbounds ", arr(f[1], f[2]), f[3], "i64", "0", "i64", f[4])
	case 11:
		return makeRecord(canonicalStore, f...)
	case 12:
		return makeRecord(canonicalBinary, f[0]+".ok", "icmp ult", "i64", f[1], f[2])
	case 13:
		return makeRecord(canonicalSelect, f[0]+".idx", f[1]+".ok", "i64", f[2], f[3])
	case 14:
		return makeRecord(canonicalGEP, f[0]+".ptr", "inbounds ", arr(f[1], f[2]), f[3], "i64", "0", "i64", f[4]+".idx")
	case 15:
		return makeRecord(canonicalLoad, f[0], f[1], f[2]+".ptr")
	case 16:
		return makeRecord(canonicalSelect, f[0]+".val", f[1]+".ok", f[2], f[3], "zeroinitializer")
	case 17:
		return makeRecord(canonicalStore, f[0], f[1]+".val", f[2]+".ptr")
	case 18:
		return makeRecord(canonicalStore, "ptr", "null", root(f[0]))
	case 19:
		return makeRecord(canonicalGEP, f[0], "", "ptr", "%sir.gc.roots", "i64", f[1])
	case 20:
		return makeRecord(canonicalLoad, f[0], "ptr", f[1])
	case 21:
		return makeRecord(canonicalStore, "ptr", f[0], f[1])
	case 22:
		return makeRecord(canonicalLoad, f...)
	case 23:
		return makeRecord(canonicalGEP, root(f[0]), "", "ptr", "%sir.gc.roots", "i64", f[1])
	case 24:
		return makeRecord(canonicalStore, "ptr", f[0], root(f[1]))
	case 25:
		return makeRecord(canonicalCast, "%sir.bool."+f[0], "zext", "i1", f[1], "i32")
	case 26:
		return makeRecord(canonicalGEP, pack(f[0])+"."+f[1], "inbounds ", arr(f[2], "ptr"), f[3], "i32", "0", "i32", f[4])
	case 27:
		return makeRecord(canonicalStore, "ptr", f[0], pack(f[1])+"."+f[2])
	case 28:
		return makeRecord(canonicalSelect, f[0], "true", "ptr", f[1], "null")
	case 29:
		return makeRecord(canonicalGEP, f[0], "inbounds ", arr(f[1], "ptr"), f[2], "i32", "0", "i32", f[3])
	case 30:
		return makeRecord(canonicalComment, "; TJ static identical private edge")
	case 31:
		return makeRecord(canonicalComment, "; TJ static identical private array edge")
	case 32:
		return makeRecord(canonicalCast, f[0], "sitofp", "i64", f[1], "double")
	case 33:
		return makeRecord(canonicalUnary, f[0], "fneg", "double", f[1])
	case 34:
		return makeRecord(canonicalBinary, f[0], "sub", "i64", "0", f[1])
	case 35:
		return makeRecord(canonicalBinary, f[0], "xor", "i1", f[1], "true")
	case 36:
		return makeRecord(canonicalBinary, f[0], "s"+f[1], "i64", f[2], f[3])
	case 37:
		return makeRecord(canonicalBinary, f...)
	case 38:
		return makeRecord(canonicalComment, "; TJ scalar region leave")
	case 39:
		return makeRecord(canonicalRet, f...)
	case 40:
		return makeRecord(canonicalBranch, f...)
	case 41:
		return makeRecord(canonicalCond, f[0], "sir.b"+f[1], "sir.b"+f[2])
	case 42:
		return makeRecord(canonicalCond, f...)
	case 43:
		return makeRecord(canonicalStackBox, f...)
	default:
		panic("invalid target instruction kind")
	}
}
