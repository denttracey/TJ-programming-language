package tj

import "testing"

func TestR22VMPackedRemap(t *testing.T) {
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
	src := vm.memory.NewBytearray(0)
	mapping := vm.memory.NewBytearray(0)
	dst := vm.memory.NewBytearray(0)
	for _, n := range []int64{2, 0, 1, 2} {
		call("compilerPackedPush", src, IntValue(n))
	}
	for _, n := range []int64{8, 9, 10} {
		call("compilerPackedPush", mapping, IntValue(n))
	}
	if call("compilerPackedRemap", dst, src, mapping, IntValue(0), IntValue(4)) != 0 {
		t.Fatal("remap failed")
	}
	for i, n := range []int64{9, 7, 8, 9} {
		if call("compilerPackedGet", dst, IntValue(int64(i))) != n {
			t.Fatal("wrong value")
		}
	}
	call("compilerPackedSet", mapping, IntValue(1), IntValue(0))
	if call("compilerPackedRemap", dst, src, mapping, IntValue(0), IntValue(4)) != 4294967295 || call("compilerPackedLen", dst) != 4 {
		t.Fatal("rollback failed")
	}
	call("compilerPackedSet", mapping, IntValue(1), IntValue(9))
	if call("compilerPackedRemap", src, src, mapping, IntValue(0), IntValue(4)) != 4 || call("compilerPackedGet", src, IntValue(7)) != 9 {
		t.Fatal("alias failed")
	}

	rows := vm.memory.NewBytearray(0)
	handles := vm.memory.NewBytearray(0)
	locations := vm.memory.NewBytearray(16)
	call("compilerPackedAppendRow", rows, IntValue(1), IntValue(7), IntValue(-4), IntValue(0), IntValue(0), IntValue(0), IntValue(0))
	call("compilerPackedAppendRow", rows, IntValue(0), IntValue(7), IntValue(-4), IntValue(0), IntValue(0), IntValue(0), IntValue(0))
	call("compilerPackedPush", handles, IntValue(0))
	call("compilerPackedPush", handles, IntValue(1))
	if call("compilerPackedIndexBlock", rows, handles, locations, IntValue(9)) != 0 {
		t.Fatal("index failed")
	}
	for i, n := range []int64{11, 2, 11, 1} {
		if call("compilerPackedGet", locations, IntValue(int64(i))) != n {
			t.Fatal("wrong definition location")
		}
	}
	if call("compilerPackedIndexBlock", rows, handles, locations, IntValue(9)) != 1 {
		t.Fatal("duplicate accepted")
	}
	if call("compilerPackedIndexBlock", rows, handles, rows, IntValue(9)) != 2 {
		t.Fatal("alias accepted")
	}
	malformed := vm.memory.NewBytearray(3)
	if call("compilerPackedRemap", malformed, src, mapping, IntValue(0), IntValue(1)) != 4294967295 {
		t.Fatal("malformed destination accepted")
	}
}
