package tj

import (
	"fmt"
	"os/exec"
	"path/filepath"
	"strings"
	"testing"
)

func bitwiseTree(x Expr) string {
	switch x := x.(type) {
	case Unary:
		return "(" + x.Op + " " + bitwiseTree(x.X) + ")"
	case Binary:
		return "(" + x.Op + " " + bitwiseTree(x.L) + " " + bitwiseTree(x.R) + ")"
	case Name:
		return x.S
	case Lit:
		return fmt.Sprint(x.V)
	}
	return fmt.Sprintf("%T", x)
}

func bitwiseParse(t *testing.T, source string) *Program {
	t.Helper()
	tokens, err := Lex(source)
	if err != nil {
		t.Fatal(err)
	}
	program, err := Parse(tokens)
	if err != nil {
		t.Fatal(err)
	}
	return program
}

func TestBitwiseLex(t *testing.T) {
	tokens, err := Lex("a<<=b>>=c&=d|=e^=f<<g>>h&i|j^k~l&&m||n!=o<=p>=q\n")
	if err != nil {
		t.Fatal(err)
	}
	var ops []string
	for _, tok := range tokens {
		if tok.Kind != "IDENT" && tok.Kind != "NEWLINE" && tok.Kind != "EOF" {
			ops = append(ops, tok.Kind)
		}
	}
	want := "<<= >>= &= |= ^= << >> & | ^ ~ && || != <= >="
	if got := strings.Join(ops, " "); got != want {
		t.Fatalf("got %q, want %q", got, want)
	}
}

func TestBitwisePrecedence(t *testing.T) {
	cases := map[string]string{
		"a||b&&c|d^e&f==g<h<<i+j*k": "(|| a (&& b (| c (^ d (& e (== f (< g (<< h (+ i (* j k))))))))))",
		"a<<b>>c":                   "(>> (<< a b) c)",
		"a^b^c":                     "(^ (^ a b) c)",
		"~a*b":                      "(* (~ a) b)",
		"~(a&b)":                    "(~ (& a b))",
		"~-a<<b":                    "(<< (~ (- a)) b)",
		"a+b<<c-d":                  "(<< (+ a b) (- c d))",
		"a&b|c^d":                   "(| (& a b) (^ c d))",
	}
	for src, want := range cases {
		t.Run(src, func(t *testing.T) {
			tokens, err := Lex(src)
			if err != nil {
				t.Fatal(err)
			}
			p := Parser{ts: tokens}
			x, err := p.expression(0)
			if err != nil {
				t.Fatal(err)
			}
			if got := bitwiseTree(x); got != want {
				t.Fatalf("got %s, want %s", got, want)
			}
		})
	}
}

func TestBitwiseFrontendTypes(t *testing.T) {
	valid := `struct S:
    x: int

fn ident[T](x: T) -> T:
    return x

fn main():
    var n: int64 = 7
    var m: int = ~n
    n &= m
    n |= 2
    n ^= 4
    n <<= 1
    n >>= 3
    let xs = []int{1}
    xs[0] ^= 7
    let mapping = {"k": 1}
    mapping["k"] <<= 2
    let s = S{x: 3}
    s.x |= 8
    for var i = 1; i < 10; i <<= 1:
        println(i)
    let inferred: int = ident(n | (m << 2))
    let ok: bool = ((n & m) == 0) || !false && true
    println(ok, inferred)
`
	if err := Check(bitwiseParse(t, valid)); err != nil {
		t.Fatal(err)
	}
	cases := []struct{ body, want string }{
		{"let n = 1 & 1.0", "operator & requires int or int64 operands"},
		{"let n = true | 1", "operator | requires int or int64 operands"},
		{"let n = 1 ^ \"s\"", "operator ^ requires int or int64 operands"},
		{"let n = 1 << true", "operator << requires int or int64 operands"},
		{"let n = 1.0 >> 1", "operator >> requires int or int64 operands"},
		{"let n = ~1.0", "operator ~ requires int or int64 operand"},
		{"let v: any = 1\n    let n = v & 1", "requires int or int64 operands"},
		{"let n = []int{1} & 1", "requires int or int64 operands"},
		{"let n = (1&false) + 1", "operator & requires int or int64 operands"},
		{"let n = 1 | 2 == 3", "requires int or int64 operands"},
		{"var n = 1.0\n    n ^= 2", "operator ^= requires int or int64 operands"},
		{"var n = 1\n    n <<= false", "operator <<= requires int or int64 operands"},
		{"let n = 1\n    n &= 2", "cannot assign to immutable binding n"},
		{"let xs = []float64{1.0}\n    xs[0] |= 1", "operator |= requires int or int64 operands"},
		{"let m = {\"k\": true}\n    m[\"k\"] >>= 1", "operator >>= requires int or int64 operands"},
	}
	for _, tc := range cases {
		t.Run(tc.body, func(t *testing.T) {
			err := Check(bitwiseParse(t, "fn main():\n    "+tc.body+"\n"))
			if err == nil || !strings.Contains(err.Error(), tc.want) {
				t.Fatalf("got %v, want %s", err, tc.want)
			}
		})
	}
}

func TestBitwiseExecutionAvailable(t *testing.T) {
	for _, body := range []string{"println(~1)", "println(1&2)", "println((1&2) | (3^4))", "var n = 1\n    n <<= 2"} {
		src := "fn main():\n    " + body + "\n"
		if _, err := LLVMIR(bitwiseParse(t, src)); err != nil {
			t.Fatalf("LLVM: %v", err)
		}
		if _, err := Compile(bitwiseParse(t, src)); err != nil {
			t.Fatalf("VM: %v", err)
		}
	}
}

func TestBitwiseSnapshotCapture(t *testing.T) {
	for _, op := range []string{"&=", "|=", "^=", "<<=", ">>="} {
		src := "fn main():\n    var n = 1\n    let f = lambda[int]():\n        n " + op + " 1\n        return n\n"
		tokens, err := Lex(src)
		if err != nil {
			t.Fatal(err)
		}
		if _, err := Parse(tokens); err == nil || !strings.Contains(err.Error(), "cannot rebind a snapshot capture") {
			t.Fatalf("%s: %v", op, err)
		}
	}
}

// The historical reference finalizer is a Go-test-only oracle. Production
// compilers deliberately require retained typed lowering even in CLI reference
// mode, so cover its boxed and scalar paths here, not via a CLI ablation.
func TestBitwiseLegacyNativeExecution(t *testing.T) {
	if _, err := exec.LookPath("clang"); err != nil {
		t.Skip("clang not installed")
	}
	for _, key := range []string{"TJ_COMPILER_REQUIRE_UNIFIED", "TJ_COMPILER_REQUIRE_RETAINED", "TJ_COMPILER_REQUIRE_TYPED", "TJ_COMPILER_RETAIN_TARGET"} {
		t.Setenv(key, "0")
	}
	source := `fn calc(a:int, b:int, n:int):
    println(a&b,a|b,a^b,~a,a<<n,a>>n)
fn main():
    calc(-7,3,1)
    calc(1,0,63)
    var i=12
    i ^= 3
    try:
        i <<= 64
    catch e:
        println(errorCode(asType(e,"Error")), i)
`
	for _, native := range []bool{true, false} {
		t.Run(fmt.Sprint(native), func(t *testing.T) {
			path := filepath.Join(t.TempDir(), "bitwise")
			if err := CompileNativeWithConfig(bitwiseParse(t, source), path, "-O0", CompilerConfig{NativeTypes: native}); err != nil {
				t.Fatal(err)
			}
			b, err := exec.Command(path).CombinedOutput()
			if err != nil || string(b) != "1 -5 -6 6 -14 -4\n0 1 1 -2 -9223372036854775808 0\nShiftOutOfRange 15\n" {
				t.Fatalf("got %q, error %v", b, err)
			}
		})
	}
}
