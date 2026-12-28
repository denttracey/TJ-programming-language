package tj

import "testing"

func TestR21VMPackedTransferAndValidation(t *testing.T) {
	p, err := Parse(mustLexR21(t, "println(1)\n"))
	if err != nil {
		t.Fatal(err)
	}
	bc, err := Compile(p)
	if err != nil {
		t.Fatal(err)
	}
	vm, err := NewVM(bc)
	if err != nil {
		t.Fatal(err)
	}
	pos := Pos{Line: 1, Col: 1}
	call := func(name string, args ...TJValue) TJValue {
		v, e := vm.call(name, args, pos)
		if e != nil {
			t.Fatal(e)
		}
		return v
	}
	rows := vm.memory.NewBytearray(0)
	handles := vm.memory.NewBytearray(0)
	call("compilerPackedAppendRow", rows, IntValue(0), IntValue(7), IntValue(-4), IntValue(0), IntValue(2), IntValue(2), IntValue(2))
	call("compilerPackedPush", handles, IntValue(0))
	if call("compilerPackedValidateRows", rows, handles, IntValue(4)).I != 0 {
		t.Fatal("valid block rejected")
	}
	if call("compilerPackedValidateRows", rows, handles, IntValue(3)).I != 2 {
		t.Fatal("bad span accepted")
	}
	frozen := call("compilerPackedTake", rows)
	if call("compilerPackedSpanGet", frozen, IntValue(3), IntValue(2), IntValue(1)).I != 2 || call("compilerPackedSpanGet", frozen, IntValue(6), IntValue(2), IntValue(0)).I != 4294967295 {
		t.Fatal("span lookup mismatch")
	}
	if call("compilerPackedLen", rows).I != 0 || call("compilerPackedRowField", frozen, IntValue(0), IntValue(2)).I != -4 {
		t.Fatal("transfer failed")
	}
	call("compilerPackedPush", rows, IntValue(99))
	if call("compilerPackedValidateRows", frozen, handles, IntValue(4)).I != 0 {
		t.Fatal("source mutation changed frozen data")
	}
	call("compilerPackedSet", handles, IntValue(0), IntValue(1))
	if call("compilerPackedValidateRows", frozen, handles, IntValue(4)).I != 1 {
		t.Fatal("bad row accepted")
	}
}
func mustLexR21(t *testing.T, s string) []Token {
	t.Helper()
	ts, e := Lex(s)
	if e != nil {
		t.Fatal(e)
	}
	return ts
}
