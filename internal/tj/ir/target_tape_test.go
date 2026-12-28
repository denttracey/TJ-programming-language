package ir

import (
	"strings"
	"testing"
)

func TestPackedTargetTapeRoundTrip(t *testing.T) {
	b := &TargetBody{Retained: true}
	b.Emit(canonicalAlloca, "%s", string(Int))
	b.Emit(canonicalAlloca, targetPack(4), targetArray(3, "ptr"))
	b.Call("%v", "i64", "tj_unbox_int", TargetArg{"ptr", "%arg0"})
	b.Cond("%arg1", "yes", "no")
	b.Label("yes")
	b.Br("join")
	b.Label("no")
	b.Br("join")
	b.Label("join")
	b.Phi("%r", "i64", []TargetArg{{"yes", "%v"}, {"no", "0"}})
	b.Ret("i64", "%r")
	tape, err := PackTargetBody(b)
	if err != nil {
		t.Fatal(err)
	}
	var w strings.Builder
	tape.Render(&w)
	if w.String() != b.String() {
		t.Fatalf("different rendering\n%s\n%s", w.String(), b.String())
	}
	records, operands, pool := tape.Counts()
	if records != len(b.Records) || operands <= pool {
		t.Fatalf("unexpected counts %d %d %d", records, operands, pool)
	}
}
func TestPackedTargetTapeRejectsInvalidField(t *testing.T) {
	b := &TargetBody{Retained: true}
	b.Emit(canonicalAlloca, "%sir.gc.roots")
	b.Ret("i64", "0")
	if _, err := PackTargetBody(b); err == nil {
		t.Fatal("invalid canonical arity accepted")
	}
	b.Records[0].Kind = 99
	if _, err := PackTargetBody(b); err == nil {
		t.Fatal("unknown opcode accepted")
	}
}
