package qualification

import (
	"bytes"
	"os"
	"testing"
)

func TestRuntimeSourceIsCanonical(t *testing.T) {
	a, e := os.ReadFile("../../runtime/tj_runtime.c")
	if e != nil {
		t.Fatal(e)
	}
	b, e := os.ReadFile("../../internal/tj/tj_runtime.c.txt")
	if e != nil {
		t.Fatal(e)
	}
	if !bytes.Equal(a, b) {
		t.Fatal("embedded runtime differs from runtime/tj_runtime.c; run scripts/bootstrap/sync-runtime.sh")
	}
}
