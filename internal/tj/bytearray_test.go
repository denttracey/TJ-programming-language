package tj

import (
	"bytes"
	"testing"
)

// Check the bytecode interpreter as well as the independent native compiler
// fixture. The arena must retain a mutable binary object through an any map.
func TestVMBytearrayContainerAndGC(t *testing.T) {
	src := `let payload = bytes.fromhex("00017f80ff")
let session: map[string]any = {"buffer": bytearray(), "flag": true, "payload": payload}
let alias = asBytearray(session["buffer"])
let data = asBytes(session["payload"])
alias.extend(data)
alias.append(255)
var i = 0
while i < 1024:
    let tmp = bytearray(64)
    tmp.writeAt(0, data)
    i += 1
asBytearray(session["buffer"]).extend(data)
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
	bc, e := Compile(p)
	if e != nil {
		t.Fatal(e)
	}
	vm, e := NewVM(bc)
	if e != nil {
		t.Fatal(e)
	}
	if e = vm.Run(); e != nil {
		t.Fatal(e)
	}
	session, ok := vm.lookup(vm.globals, "session")
	if !ok {
		t.Fatal("session lost")
	}
	buf, ok := vm.memory.GetIndex(session, vm.memory.StringValue("buffer"))
	if !ok {
		t.Fatal("buffer lost")
	}
	raw, ok := vm.memory.BinaryData(buf)
	if !ok || !bytes.Equal(raw, []byte{0, 1, 127, 128, 255, 255, 0, 1, 127, 128, 255}) {
		t.Fatalf("binary data: %x", raw)
	}
	pos := Pos{Line: 1, Col: 1}
	snapshot, e := vm.call("bytes", []TJValue{buf}, pos)
	if e != nil {
		t.Fatal(e)
	}
	_, e = vm.call("buffer_clear", []TJValue{buf}, pos)
	if e != nil {
		t.Fatal(e)
	}
	after, ok := vm.memory.BinaryData(snapshot)
	if !ok || len(after) != 11 {
		t.Fatal("immutable snapshot changed")
	}
	if _, e = vm.call("asBytes", []TJValue{buf}, pos); e == nil {
		t.Fatal("wrong cast accepted")
	}
	if _, e = vm.call("buffer_writeAt", []TJValue{buf, IntValue(0), snapshot}, pos); e == nil {
		t.Fatal("out-of-range write accepted")
	}
	_, _, collections, reclaimed := vm.HeapStats()
	if collections == 0 || reclaimed == 0 {
		t.Fatal("GC did not run")
	}
}
