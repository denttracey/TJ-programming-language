package tj

import (
	"math"
	"testing"
)

func TestTaggedValuesAndArena(t *testing.T) {
	m := NewTJMemory()
	s := m.StringValue("alpha")
	a := m.NewArray([]TJValue{IntValue(7), s})
	o, ok := m.Object(a)
	if !ok || o.Array[0].I != 7 {
		t.Fatal("bad array handle")
	}
	if got := m.Format(a); got != "[7, alpha]" {
		t.Fatalf("format: %s", got)
	}
	if !EqualValue(s, m.StringValue("alpha")) {
		t.Fatal("strings were not interned")
	}
}
func TestArenaCycleCollection(t *testing.T) {
	m := NewTJMemory()
	a := m.NewArray(nil)
	o, _ := m.Object(a)
	o.Array = append(o.Array, a)
	dead := m.NewArray([]TJValue{IntValue(99)})
	m.Collect([]TJValue{a})
	if _, ok := m.Object(a); !ok {
		t.Fatal("live cycle collected")
	}
	if _, ok := m.Object(dead); ok {
		t.Fatal("unreachable object survived")
	}
	_, _, collections, reclaimed, _ := m.Stats()
	if collections != 1 || reclaimed != 1 {
		t.Fatalf("stats %d %d", collections, reclaimed)
	}
}
func TestInternedStringHandlesRemainStable(t *testing.T) {
	m := NewTJMemory()
	live := m.StringValue("keep")
	m.StringValue("drop")
	m.Collect([]TJValue{live})
	if got, _ := m.String(live.S); got != "keep" {
		t.Fatalf("string handle invalid after GC: %q", got)
	}
}

func TestBytecodeConstantFolding(t *testing.T) {
	p := Pos{Line: 1, Col: 1}
	in := []Instruction{{Op: OpConst, V: IntValue(2), P: p}, {Op: OpConst, V: IntValue(3), P: p}, {Op: OpBinary, S: "+", P: p}}
	out := OptimizeInstructions(in)
	if len(out) != 1 || out[0].Op != OpConst || out[0].V != IntValue(5) {
		t.Fatalf("unexpected optimized code: %#v", out)
	}
}

// Stress the tagged arena independently of Go's object graph. Every retained
// edge is a TJValue handle; unreachable cycles must be reclaimed together.
func TestTJMemoryMillionAllocations(t *testing.T) {
	m := NewTJMemory()
	roots := make([]TJValue, 0, 32)
	for i := 0; i < 2_000_000; i++ {
		v := m.NewArray([]TJValue{IntValue(int64(i))})
		if i%32768 == 0 {
			roots = append(roots, v)
		}
		if i%1024 == 1023 {
			m.MaybeCollect(roots)
		}
	}
	m.Collect(roots)
	objects, allocations, collections, reclaimed, _ := m.Stats()
	if allocations != 2_000_000 {
		t.Fatalf("allocations=%d, want 2000000", allocations)
	}
	if objects != len(roots) {
		t.Fatalf("live objects=%d, want %d", objects, len(roots))
	}
	if collections == 0 || reclaimed < 1_999_000 {
		t.Fatalf("GC did not reclaim expected garbage: collections=%d reclaimed=%d", collections, reclaimed)
	}
}

func TestTJMemoryLargeCyclicGraph(t *testing.T) {
	m := NewTJMemory()
	const n = 100_000
	nodes := make([]TJValue, n)
	for i := range nodes {
		nodes[i] = m.NewArray(nil)
	}
	for i := range nodes {
		o, _ := m.Object(nodes[i])
		o.Array = append(o.Array, nodes[(i+1)%n])
	}
	m.Collect([]TJValue{nodes[0]})
	if got, _, _, _, _ := m.Stats(); got != n {
		t.Fatalf("reachable cycle retained %d objects, want %d", got, n)
	}
	m.Collect(nil)
	if got, _, _, reclaimed, _ := m.Stats(); got != 0 || reclaimed != n {
		t.Fatalf("unrooted cycle: objects=%d reclaimed=%d", got, reclaimed)
	}
}

func TestVMCollectsDuringExecutionAndKeepsLiveRoots(t *testing.T) {
	src := `let keep = [99]
fn main():
    var total = 0
    for i := 0; i < 50000; i++:
        let transient = [i]
        total += transient[0]
`
	tokens, err := Lex(src)
	if err != nil {
		t.Fatal(err)
	}
	program, err := Parse(tokens)
	if err != nil {
		t.Fatal(err)
	}
	bc, err := Compile(program)
	if err != nil {
		t.Fatal(err)
	}
	vm, err := NewVM(bc)
	if err != nil {
		t.Fatal(err)
	}
	if err = vm.Run(); err != nil {
		t.Fatal(err)
	}
	objects, allocations, collections, reclaimed := vm.HeapStats()
	if allocations < 50000 || collections == 0 || reclaimed == 0 {
		t.Fatalf("execution GC not exercised: objects=%d allocations=%d collections=%d reclaimed=%d", objects, allocations, collections, reclaimed)
	}
	keep, ok := vm.lookup(vm.globals, "keep")
	if !ok {
		t.Fatal("global root disappeared during execution")
	}
	if got, ok := vm.memory.GetIndex(keep, IntValue(0)); !ok || got.I != 99 {
		t.Fatalf("global root was corrupted: %#v", got)
	}
}

func TestTJStringsAcrossVMOperations(t *testing.T) {
	src := `let joined = "tj" + "vm"
let upper = toUpper(joined)
let first = upper[0]
`
	tokens, err := Lex(src)
	if err != nil {
		t.Fatal(err)
	}
	program, err := Parse(tokens)
	if err != nil {
		t.Fatal(err)
	}
	bc, err := Compile(program)
	if err != nil {
		t.Fatal(err)
	}
	vm, err := NewVM(bc)
	if err != nil {
		t.Fatal(err)
	}
	if err = vm.Run(); err != nil {
		t.Fatal(err)
	}
	joined, ok := vm.lookup(vm.globals, "joined")
	if !ok || vm.memory.Format(joined) != "tjvm" {
		t.Fatalf("joined string = %v", vm.memory.Format(joined))
	}
	upper, ok := vm.lookup(vm.globals, "upper")
	if !ok || vm.memory.Format(upper) != "TJVM" {
		t.Fatalf("upper string = %v", vm.memory.Format(upper))
	}
	first, ok := vm.lookup(vm.globals, "first")
	if !ok || vm.memory.Format(first) != "T" {
		t.Fatalf("indexed string = %v", vm.memory.Format(first))
	}
}

func TestTypedZeroValuesUseTJRepresentations(t *testing.T) {
	src := `var count: int
var label: string
let countSnapshot = count
let labelSnapshot = label
`
	tokens, err := Lex(src)
	if err != nil {
		t.Fatal(err)
	}
	program, err := Parse(tokens)
	if err != nil {
		t.Fatal(err)
	}
	bc, err := Compile(program)
	if err != nil {
		t.Fatal(err)
	}
	vm, err := NewVM(bc)
	if err != nil {
		t.Fatal(err)
	}
	if err = vm.Run(); err != nil {
		t.Fatal(err)
	}
	if x, ok := vm.lookup(vm.globals, "countSnapshot"); !ok || x.Tag != ValueInt || x.I != 0 {
		t.Fatalf("bad int zero value: %#v", x)
	}
	if x, ok := vm.lookup(vm.globals, "labelSnapshot"); !ok || x.Tag != ValueString || vm.memory.Format(x) != "" {
		t.Fatalf("bad string zero value: %#v", x)
	}

}

func TestLanguageNaNEquality(t *testing.T) {
	nan := FloatValue(math.NaN())
	equal, err := applyTJBinary("==", nan, nan, nil)
	if err != nil || equal.B {
		t.Fatalf("NaN equality: %v %v", equal, err)
	}
	unequal, err := applyTJBinary("!=", nan, nan, nil)
	if err != nil || !unequal.B {
		t.Fatalf("NaN inequality: %v %v", unequal, err)
	}
	// Preserve the existing VM map-key comparison contract independently.
	if !EqualValue(nan, nan) {
		t.Fatal("map key equivalence changed")
	}
}
