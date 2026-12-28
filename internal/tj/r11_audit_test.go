package tj

import (
	"net"
	"strings"
	"testing"
)

func TestR11LegacyRootDiagnostics(t *testing.T) {
	for _, header := range []string{"define i64 @tj_fn_ptr_add(i64 %ptr_arg) {", "define i64 @tj_fn_add(i64 %a, double %b) {"} {
		if !scalarLeafSignature(header) {
			t.Fatalf("scalar signature rejected: %s", header)
		}
	}
	for _, header := range []string{"define i64 @tj_fn_add(ptr %a) {", "define i64 @tj_fn_add(i64 noundef %a) {", "define ptr @tj_fn_add(i64 %a) {"} {
		if scalarLeafSignature(header) {
			t.Fatalf("unsafe signature accepted: %s", header)
		}
	}
	cfg := ConfigForLevel("")
	for _, text := range []string{"define i64 @tj_fn_x() {\nwrong:\n  ret i64 1\n}\n", "define i64 @tj_fn_x() {\nentry:\n"} {
		if _, err := gcRootIRWithConfig(text, cfg); err == nil {
			t.Fatal("missing malformed IR diagnostic")
		}
	}
	text, err := gcRootFunction([]string{"define i64 @tj_fn_ptr_add(i64 %ptr_arg) {\n", "entry:\n", "  ret i64 %ptr_arg\n", "}\n"}, cfg, true)
	if err != nil || strings.Contains(text, "@tj_gc_enter") || !strings.Contains(text, "@tj_scalar_enter") {
		t.Fatalf("incorrect leaf: %v %s", err, text)
	}
}
func TestR11VMConnectionOwnership(t *testing.T) {
	a, e := NewVM(&Bytecode{Version: 2})
	if e != nil {
		t.Fatal(e)
	}
	b, e := NewVM(&Bytecode{Version: 2})
	if e != nil {
		t.Fatal(e)
	}
	left, right := net.Pipe()
	defer right.Close()
	a.conns[1000] = left
	a.connPending[1000] = []byte{1}
	if b.conns[1000] != nil {
		t.Fatal("VM connection leaked across instances")
	}
	a.closeConnections()
	if len(a.conns) != 0 || len(a.connPending) != 0 {
		t.Fatal("VM connection not retired")
	}
	if _, e = left.Write([]byte{1}); e == nil {
		t.Fatal("VM connection not closed")
	}
}
func assertTokenShape(t *testing.T, ts []Token) {
	t.Helper()
	if len(ts) == 0 || ts[len(ts)-1].Kind != "EOF" {
		t.Fatal("missing terminal EOF")
	}
	depth := 0
	for i, tok := range ts {
		switch tok.Kind {
		case "EOF":
			if i != len(ts)-1 {
				t.Fatal("embedded EOF")
			}
		case "INDENT":
			depth++
		case "DEDENT":
			depth--
			if depth < 0 {
				t.Fatal("unbalanced indentation")
			}
		}
	}
	if depth != 0 {
		t.Fatal("unclosed indentation")
	}
}
func FuzzR11TokenSugar(f *testing.F) {
	for _, src := range []string{
		"fn main():\n    println(1)\n",
		"fn f() -> Result[int,string]:\n    let x = g()?\n    return Result[int,string].Ok(x)\n",
		"fn identity[T](x:T)->T:\n    return x\nfn main():\n    println(identity[int](1))\n",
		"fn main():\n    let f = fnref[int,int](foo)\n",
		"fn main():\n    let x = ?\n",
	} {
		f.Add(src)
	}
	f.Fuzz(func(t *testing.T, src string) {
		if len(src) > 8192 {
			t.Skip()
		}
		ts, err := Lex(src)
		if err != nil {
			return
		}
		for _, pass := range []func([]Token) ([]Token, error){newTemplateContext().callableTypes, newTemplateContext().expand} {
			// Each pass gets its own input; some passes legitimately mutate tokens.
			out, err := pass(append([]Token(nil), ts...))
			if err == nil {
				assertTokenShape(t, out)
			}
		}
	})
}
