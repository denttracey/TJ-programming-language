package ir

import (
	"os"
	"path/filepath"
	"regexp"
	"strconv"
	"testing"
)

// The mutable Go graph and native graph have exactly the same opcode ABI.
func TestNativeOpcodeParity(t *testing.T) {
	source, err := os.ReadFile("../../../selfhost/ir/model.tj")
	if err != nil {
		t.Fatal(err)
	}
	defs := map[string]int{}
	for _, m := range regexp.MustCompile(`fn (sirOp\w+)\(\)\s*->\s*int:\s*return (\d+)`).FindAllSubmatch(source, -1) {
		n, err := strconv.Atoi(string(m[2]))
		if err != nil {
			t.Fatal(err)
		}
		defs[string(m[1])] = n
	}
	re := regexp.MustCompile(`if op\s*==\s*"([^"]+)":\s*return (sirOp\w+)\(\)`)
	found := map[Op]bool{}
	for _, m := range re.FindAllSubmatch(source, -1) {
		n, ok := defs[string(m[2])]
		if !ok {
			t.Fatalf("undefined opcode constant %s", m[2])
		}
		op := Op(n)
		if op.String() != string(m[1]) {
			t.Fatalf("opcode %d: Go %q, native %q", n, op.String(), m[1])
		}
		if found[op] {
			t.Fatalf("duplicate opcode %d", n)
		}
		found[op] = true
	}
	paths, err := filepath.Glob("../../../selfhost/ir/*.tj")
	if err != nil {
		t.Fatal(err)
	}
	paths = append(paths, "../../../selfhost/llvmgen.tj")
	construct := regexp.MustCompile(`sirEmitCode\([^\n]*,\s*[1-9]\d*\s*,\s*"|sirMakeInstruction(?:In)?\([^\n]*,\s*[1-9]\d*\s*,\s*sirPackVector`)
	literal := regexp.MustCompile(`\b(?:op|instOp)\s*(?:==|!=|>=|<=|>|<|=(?:[^=]|$))\s*[1-9]\d*\b`)
	for _, path := range paths {
		body, err := os.ReadFile(path)
		if err != nil {
			t.Fatal(err)
		}
		if match := construct.Find(body); match != nil {
			t.Fatalf("unnamed opcode constructor at %s: %s", path, match)
		}
		if match := literal.Find(body); match != nil {
			t.Fatalf("unnamed opcode at %s: %s", path, match)
		}
	}
	if len(found) != len(opcodeNames)-1 {
		t.Fatalf("opcode count=%d want %d", len(found), len(opcodeNames)-1)
	}
}
