package tj

import (
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"testing"
)

func TestLLVMIRUsesNativeFunctions(t *testing.T) {
	src := `fn add(a: int, b: int) -> int:
    return a + b
fn main():
    println(add(20, 22))
`
	ts, e := Lex(src)
	if e != nil {
		t.Fatal(e)
	}
	p, e := Parse(ts)
	if e != nil {
		t.Fatal(e)
	}
	ir, e := LLVMIR(p)
	if e != nil {
		t.Fatal(e)
	}
	if !strings.Contains(ir, "define i64 @tj_fn_add") || strings.Contains(ir, "OpCall") {
		t.Fatalf("unexpected LLVM output:\n%s", ir)
	}
	if !strings.Contains(ir, "declare ptr @tj_print_fixed(i32, ptr)") || strings.Contains(ir, "call ptr @tj_println(") {
		t.Fatalf("LLVM output must use the portable fixed-argument runtime ABI:\n%s", ir)
	}
}
func TestNativeCompilerFactorial(t *testing.T) {
	if _, e := exec.LookPath("clang"); e != nil {
		t.Skip("clang not installed")
	}
	src := `fn factorial(n: int) -> int:
    if n <= 1:
        return 1
    else:
        return n * factorial(n - 1)
fn main():
    println(factorial(6))
`
	ts, e := Lex(src)
	if e != nil {
		t.Fatal(e)
	}
	p, e := Parse(ts)
	if e != nil {
		t.Fatal(e)
	}
	exe := filepath.Join(t.TempDir(), "factorial")
	if e = CompileNative(p, exe); e != nil {
		t.Fatal(e)
	}
	b, e := exec.Command(exe).CombinedOutput()
	if e != nil {
		t.Fatal(e, string(b))
	}
	if strings.TrimSpace(string(b)) != "720" {
		t.Fatalf("got %q", b)
	}
	if _, e = os.Stat(exe); e != nil {
		t.Fatal(e)
	}
}

func TestNativeStringAndArrayCompilerBuiltins(t *testing.T) {
	if _, e := exec.LookPath("clang"); e != nil {
		t.Skip("clang not installed")
	}
	src := `fn main():
    let s = "hello"
    let parts = split("a,b,c", ",")
    var values = [1]
    push(values, 2)
    println(charAt(s, 1), substr(s, 1, 3), len(parts), len(values), toString(42), isDigit("7"))
`
	ts, e := Lex(src)
	if e != nil {
		t.Fatal(e)
	}
	p, e := Parse(ts)
	if e != nil {
		t.Fatal(e)
	}
	exe := filepath.Join(t.TempDir(), "builtins")
	if e = CompileNative(p, exe); e != nil {
		t.Fatal(e)
	}
	b, e := exec.Command(exe).CombinedOutput()
	if e != nil {
		t.Fatal(e, string(b))
	}
	if strings.TrimSpace(string(b)) != "e ell 3 2 42 true" {
		t.Fatalf("got %q", b)
	}
}

func TestNativeAggregateFormatting(t *testing.T) {
	if _, e := exec.LookPath("clang"); e != nil {
		t.Skip("clang not installed")
	}
	src := `struct Person:
    name: string
    age: int
fn main():
    let values = [10, 20]
    let data = {"name": "Ada", "active": true}
    let person = Person{name: "Ada", age: 36}
    println(values)
    println(data)
    println(person)
`
	ts, e := Lex(src)
	if e != nil {
		t.Fatal(e)
	}
	p, e := Parse(ts)
	if e != nil {
		t.Fatal(e)
	}
	if e = Check(p); e != nil {
		t.Fatal(e)
	}
	exe := filepath.Join(t.TempDir(), "aggregates")
	if e = CompileNative(p, exe); e != nil {
		t.Fatal(e)
	}
	b, e := exec.Command(exe).CombinedOutput()
	if e != nil {
		t.Fatal(e, string(b))
	}
	want := "[10, 20]\n{\"name\": \"Ada\", \"active\": true}\nPerson{age: 36, name: \"Ada\"}\n"
	if string(b) != want {
		t.Fatalf("aggregate formatting mismatch\nwant: %q\n got: %q", want, string(b))
	}
}

func TestNativeClassConstructorsMethodsAndInheritance(t *testing.T) {
	if _, e := exec.LookPath("clang"); e != nil {
		t.Skip("clang not installed")
	}
	src := `class Base:
    name: string
    fn init(self, name: string):
        self.name = name
    fn label(self) -> string:
        return self.name
class Child extends Base:
    age: int
    fn label(self) -> string:
        return self.name + "!"
    fn setAge(self, age: int) -> int:
        self.age = age
        return self.age
    fn labelAge(self, age: int) -> string:
        return self.name
fn main():
    let child = Child("Ada")
    println(child.label(), child.setAge(7), child.name, child.labelAge(9))
`
	ts, e := Lex(src)
	if e != nil {
		t.Fatal(e)
	}
	p, e := Parse(ts)
	if e != nil {
		t.Fatal(e)
	}
	if e = Check(p); e != nil {
		t.Fatal(e)
	}
	ir, e := LLVMIR(p)
	if e != nil {
		t.Fatal(e)
	}
	if !strings.Contains(ir, "define i64 @tj_method_Child_setAge(ptr %arg0, i64 %arg1)") || !strings.Contains(ir, "call i64 @tj_method_Child_setAge(ptr") || !strings.Contains(ir, "define ptr @tj_method_Child_labelAge(ptr %arg0, i64 %arg1)") {
		t.Fatalf("expected typed class method parameters and return value:\n%s", ir)
	}
	exe := filepath.Join(t.TempDir(), "classes")
	if e = CompileNative(p, exe); e != nil {
		t.Fatal(e)
	}
	b, e := exec.Command(exe).CombinedOutput()
	if e != nil {
		t.Fatal(e, string(b))
	}
	if got := strings.TrimSpace(string(b)); got != "Ada! 7 Ada Ada" {
		t.Fatalf("got %q", got)
	}
}

func TestClassVisibilityIsEnforced(t *testing.T) {
	src := `class Secret:
    private value: int
    fn init(self, value: int):
        self.value = value
fn main():
    let secret = Secret(9)
    println(secret.value)
`
	ts, e := Lex(src)
	if e != nil {
		t.Fatal(e)
	}
	p, e := Parse(ts)
	if e != nil {
		t.Fatal(e)
	}
	if e = Check(p); e == nil || !strings.Contains(e.Error(), "private") {
		t.Fatalf("expected private-field diagnostic, got %v", e)
	}
}

func TestClassPrivateMethodAndInheritanceCycleDiagnostics(t *testing.T) {
	privateMethod := `class Vault:
    private fn secret(self) -> int:
        return 42
fn main():
    let v = Vault()
    println(v.secret())
`
	ts, e := Lex(privateMethod)
	if e != nil {
		t.Fatal(e)
	}
	p, e := Parse(ts)
	if e != nil {
		t.Fatal(e)
	}
	if e = Check(p); e == nil || !strings.Contains(e.Error(), "private") {
		t.Fatalf("expected private-method diagnostic, got %v", e)
	}
	cycle := `class A extends B:
    value: int
class B extends A:
    other: int
fn main():
    let a = A()
`
	ts, e = Lex(cycle)
	if e != nil {
		t.Fatal(e)
	}
	p, e = Parse(ts)
	if e != nil {
		t.Fatal(e)
	}
	if e = Check(p); e == nil || !strings.Contains(e.Error(), "inheritance cycle") {
		t.Fatalf("expected inheritance-cycle diagnostic, got %v", e)
	}
}

func TestNativeFileArgsAndSafeProcessBuiltins(t *testing.T) {
	if _, e := exec.LookPath("clang"); e != nil {
		t.Skip("clang not installed")
	}
	dir := t.TempDir()
	file := filepath.Join(dir, "native-api.txt")
	quoted := strings.ReplaceAll(file, `\\`, `\\\\`)
	quoted = strings.ReplaceAll(quoted, `"`, `\\"`)
	src := `import "native/filesystem"
fn main():
    writeFile("` + quoted + `", "native io")
    let contents = readFile("` + quoted + `")
    println(contents)
    println(len(args()))
    println(arg(0))
    println(runProcess("/usr/bin/printf", ["%s:%s", "safe", "argv"]))
    runProcess("/usr/bin/printf", ["%s", "$(echo injected); *"])
    println(runProcess("/usr/bin/false", ["ignored"]))
`
	ts, e := Lex(src)
	if e != nil {
		t.Fatal(e)
	}
	p, e := Parse(ts)
	if e != nil {
		t.Fatal(e)
	}
	if e = Check(p); e != nil {
		t.Fatal(e)
	}
	exe := filepath.Join(dir, "native-api")
	if e = CompileNative(p, exe); e != nil {
		t.Fatal(e)
	}
	cmd := exec.Command(exe, "first-argument", "second")
	b, e := cmd.CombinedOutput()
	if e != nil {
		t.Fatalf("program failed: %v: %s", e, b)
	}
	want := "native io\n2\nfirst-argument\nsafe:argv0\n$(echo injected); *1\n"
	if string(b) != want {
		t.Fatalf("output mismatch\n got: %q\nwant: %q", b, want)
	}
	written, e := os.ReadFile(file)
	if e != nil {
		t.Fatal(e)
	}
	if string(written) != "native io" {
		t.Fatalf("file contents = %q", written)
	}
}

func TestNativeJoinStringsLinearBuilder(t *testing.T) {
	if _, e := exec.LookPath("clang"); e != nil {
		t.Skip("clang not installed")
	}
	src := `fn main():
    let parts = ["alpha", "beta", "gamma"]
    println(joinStrings(parts, "::"))
`
	ts, e := Lex(src)
	if e != nil {
		t.Fatal(e)
	}
	p, e := Parse(ts)
	if e != nil {
		t.Fatal(e)
	}
	exe := filepath.Join(t.TempDir(), "join")
	if e = CompileNative(p, exe); e != nil {
		t.Fatal(e)
	}
	b, e := exec.Command(exe).CombinedOutput()
	if e != nil {
		t.Fatal(e, string(b))
	}
	if strings.TrimSpace(string(b)) != "alpha::beta::gamma" {
		t.Fatalf("got %q", b)
	}
}

func TestLLVMConstantFoldsPrimitiveExpressions(t *testing.T) {
	src := `fn main():
    println((2 + 3) * 4, 1.5 + 2.5, true && false)
`
	ts, err := Lex(src)
	if err != nil {
		t.Fatal(err)
	}
	p, err := Parse(ts)
	if err != nil {
		t.Fatal(err)
	}
	ir, err := LLVMIR(p)
	if err != nil {
		t.Fatal(err)
	}
	if strings.Contains(ir, "call ptr @tj_binary") || strings.Contains(ir, "call ptr @tj_unary") {
		t.Fatalf("constant primitive expressions should not call boxed arithmetic helpers:\n%s", ir)
	}
}

func TestNativeTypedPrimitiveLocalsAndParameters(t *testing.T) {
	if _, err := exec.LookPath("clang"); err != nil {
		t.Skip("clang not installed")
	}
	src := `fn sum(a: int, b: int) -> int:
    var total: int = a + b
    var i: int = 0
    while i < 1000:
        total = total + 1
        i = i + 1
    return total
fn main():
    println(sum(20, 22))
`
	ts, err := Lex(src)
	if err != nil {
		t.Fatal(err)
	}
	p, err := Parse(ts)
	if err != nil {
		t.Fatal(err)
	}
	ir, err := LLVMIR(p)
	if err != nil {
		t.Fatal(err)
	}
	if !strings.Contains(ir, "define i64 @tj_fn_sum(i64 %arg0, i64 %arg1)") {
		t.Fatalf("expected unboxed integer parameters:\n%s", ir)
	}
	if !strings.Contains(ir, " = add i64 ") {
		t.Fatalf("expected direct integer addition:\n%s", ir)
	}
	exe := filepath.Join(t.TempDir(), "typed-primitives")
	if err = CompileNative(p, exe); err != nil {
		t.Fatal(err)
	}
	out, err := exec.Command(exe).CombinedOutput()
	if err != nil {
		t.Fatalf("run failed: %v: %s", err, out)
	}
	if strings.TrimSpace(string(out)) != "1042" {
		t.Fatalf("got %q, want 1042", out)
	}
}

func TestNativeTypedFloatAndBoolLocals(t *testing.T) {
	src := `fn main():
    let x: float64 = 1.5
    let y: float64 = x * 2.0
    let ok: bool = y >= 3.0
    println(ok)
`
	ts, err := Lex(src)
	if err != nil {
		t.Fatal(err)
	}
	p, err := Parse(ts)
	if err != nil {
		t.Fatal(err)
	}
	ir, err := LLVMIR(p)
	if err != nil {
		t.Fatal(err)
	}
	for _, want := range []string{"fmul double", "fcmp oge double", "alloca double", "alloca i1"} {
		if !strings.Contains(ir, want) {
			t.Fatalf("missing %q in typed IR:\n%s", want, ir)
		}
	}
}

func TestNativeInferenceForImmutableLocalsAndTypedReturns(t *testing.T) {
	if _, e := exec.LookPath("clang"); e != nil {
		t.Skip("clang not installed")
	}
	src := `fn add(a: int, b: int) -> int:
    return a + b
fn main():
    let base = 40
    let answer = add(base, 2)
    println(answer)
`
	ts, e := Lex(src)
	if e != nil {
		t.Fatal(e)
	}
	p, e := Parse(ts)
	if e != nil {
		t.Fatal(e)
	}
	ir, e := LLVMIR(p)
	if e != nil {
		t.Fatal(e)
	}
	if !strings.Contains(ir, "define i64 @tj_fn_add(i64 %arg0, i64 %arg1)") || !strings.Contains(ir, "alloca i64") {
		t.Fatalf("expected typed return ABI and inferred immutable locals:\\n%s", ir)
	}
	exe := filepath.Join(t.TempDir(), "inferred-locals")
	if e = CompileNative(p, exe); e != nil {
		t.Fatal(e)
	}
	out, e := exec.Command(exe).CombinedOutput()
	if e != nil {
		t.Fatalf("run failed: %v: %s", e, out)
	}
	if strings.TrimSpace(string(out)) != "42" {
		t.Fatalf("got %q, want 42", out)
	}
}

func TestNativeTypedAggregateElementReads(t *testing.T) {
	if _, e := exec.LookPath("clang"); e != nil {
		t.Skip("clang not installed")
	}
	src := `struct Point:
    x: int
    y: int
fn main():
    let point = Point{x: 20, y: 22}
    let values = [20, 22]
    let weights = {"left": 20, "right": 22}
    println(point.x + point.y, values[0] + values[1], weights["left"] + weights["right"])
`
	ts, e := Lex(src)
	if e != nil {
		t.Fatal(e)
	}
	p, e := Parse(ts)
	if e != nil {
		t.Fatal(e)
	}
	ir, e := LLVMIR(p)
	if e != nil {
		t.Fatal(e)
	}
	for _, expected := range []string{"call i64 @tj_field_int", "call i64 @tj_index_int"} {
		if !strings.Contains(ir, expected) {
			t.Fatalf("expected typed aggregate accessor %q:\\n%s", expected, ir)
		}
	}
	exe := filepath.Join(t.TempDir(), "typed-aggregates")
	if e = CompileNative(p, exe); e != nil {
		t.Fatal(e)
	}
	out, e := exec.Command(exe).CombinedOutput()
	if e != nil {
		t.Fatalf("run failed: %v: %s", e, out)
	}
	if strings.TrimSpace(string(out)) != "42 42 42" {
		t.Fatalf("got %q, want 42 42 42", out)
	}
}

func TestCompilerRootFrames(t *testing.T) {
	src := `fn keep(s: string) -> string:
    return s + "!"
fn main():
    var i = 0
    while i < 100:
        let label = keep(intToString(i))
        if label != intToString(i) + "!":
            throw "root lost"
        i = i + 1
    println("ok")
`
	tokens, err := Lex(src)
	if err != nil {
		t.Fatal(err)
	}
	p, err := Parse(tokens)
	if err != nil {
		t.Fatal(err)
	}
	ir, err := LLVMIR(p)
	if err != nil {
		t.Fatal(err)
	}
	for _, needle := range []string{"@tj_gc_enter(ptr %tj.gc.frame", "store ptr %", "@tj_gc_poll()", "@tj_gc_leave(ptr %tj.gc.frame)", "zeroinitializer, ptr %tj.gc.roots"} {
		if !strings.Contains(ir, needle) {
			t.Fatalf("missing GC instruction: %s", needle)
		}
	}
	inEntry := false
	for _, line := range strings.Split(ir, "\n") {
		if line == "entry:" {
			inEntry = true
			continue
		}
		if strings.HasSuffix(line, ":") || line == "}" {
			inEntry = false
		}
		if strings.Contains(line, " = alloca ") && !inEntry {
			t.Fatalf("stack allocation outside entry: %s", line)
		}
	}
	if _, err := exec.LookPath("clang"); err != nil {
		t.Skip("clang unavailable")
	}
	exe := filepath.Join(t.TempDir(), "gc-root-test")
	if err := CompileNative(p, exe); err != nil {
		t.Fatal(err)
	}
	cmd := exec.Command(exe)
	cmd.Env = append(os.Environ(), "TJ_DISABLE_GC=0", "TJ_REQUIRE_GC=1", "TJ_GC_STRESS_EVERY=1", "TJ_GC_TRACE=1")
	result, err := cmd.CombinedOutput()
	if err != nil || !strings.Contains(string(result), "ok") || !strings.Contains(string(result), "TJ GC: collections=") {
		t.Fatalf("forced collection failed: %v: %s", err, result)
	}
}
