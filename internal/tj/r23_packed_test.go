package tj

import "testing"

func TestR23VMDefinitionLookup(t *testing.T) {
	p, e := Parse(mustLexR21(t, "println(1)\n"))
	if e != nil {
		t.Fatal(e)
	}
	bc, e := Compile(p)
	if e != nil {
		t.Fatal(e)
	}
	vm, e := NewVM(bc)
	if e != nil {
		t.Fatal(e)
	}
	call := func(n string, a ...TJValue) int64 {
		v, e := vm.call(n, a, Pos{Line: 1, Col: 1})
		if e != nil {
			t.Fatal(e)
		}
		return v.I
	}
	packed := func(values ...int64) TJValue {
		b := vm.memory.NewBytearray(0)
		for _, n := range values {
			call("compilerPackedPush", b, IntValue(n))
		}
		return b
	}
	l := packed(1, 0, 2, 2, 3, 1, 4, 1, 0, 0)
	types := packed(1, 8, 9, 10, 0)
	d := packed(1, 3, 2, 2, 3, 3)
	for _, tc := range []struct{ id, block, index, want int64 }{{0, 2, 0, 4294967295}, {1, 0, 1, 0}, {1, 0, 2, 8}, {1, 2, 0, 8}, {2, 2, 1, 0}, {2, 1, 1, 9}, {3, 1, 1, 0}, {4, 1, 1, 0}, {-1, 0, 0, 0}, {1, 3, 1, 0}} {
		if got := call("compilerPackedDefAt", l, types, d, IntValue(tc.id), IntValue(tc.block), IntValue(tc.index)); got != tc.want {
			t.Fatalf("%+v got %d", tc, got)
		}
	}
	if call("compilerPackedCFG", l, types, d, packed(), packed()) != 3 {
		t.Fatal("VM reference fallback expected")
	}
}
