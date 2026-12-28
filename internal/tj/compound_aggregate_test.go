package tj

import (
	"os/exec"
	"path/filepath"
	"strings"
	"testing"
)

func TestAggregateCompoundAssignment(t *testing.T) {
	src := `struct Counter:
    value: int
fn result() -> int:
    let c = Counter{value: 10}
    let a = []int{20}
    c.value += 4
    c.value++
    c.value -= 2
    a[0] -= 4
    a[0]++
    a[0] += 2
    return c.value * 100 + a[0]
fn main():
    println(result())
`
	tokens, e := Lex(src)
	if e != nil {
		t.Fatal(e)
	}
	p, e := Parse(tokens)
	if e != nil {
		t.Fatal(e)
	}
	bc, e := Compile(p)
	if e != nil {
		t.Fatal(e)
	}
	data, e := MarshalBytecode(bc)
	if e != nil {
		t.Fatal(e)
	}
	bc, e = UnmarshalBytecode(data)
	if e != nil {
		t.Fatal(e)
	}
	vm, e := NewVM(bc)
	if e != nil {
		t.Fatal(e)
	}
	v, e := vm.call("result", nil, Pos{1, 1})
	if e != nil || v.Tag != ValueInt || v.I != 1319 {
		t.Fatalf("VM got %v %v", v, e)
	}
	if _, e = exec.LookPath("clang"); e != nil {
		t.Skip("clang unavailable")
	}
	exe := filepath.Join(t.TempDir(), "test")
	if e = CompileNative(p, exe); e != nil {
		t.Fatal(e)
	}
	b, e := exec.Command(exe).CombinedOutput()
	if e != nil || strings.TrimSpace(string(b)) != "1319" {
		t.Fatalf("native: %s %v", b, e)
	}
}
