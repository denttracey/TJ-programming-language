package tj

import (
	"strings"
	"testing"
)

func TestCompactLocalRoots(t *testing.T) {
	allocas := "  %local = alloca ptr\n"
	body := "  store ptr %a, ptr %local\n  %tj.gc.r0 = getelementptr ptr, ptr %tj.gc.roots, i64 0\n  store ptr %a, ptr %tj.gc.r0\n  br i1 %flag, label %yes, label %no\nyes:\n  store ptr %b, ptr %local\n  %tj.gc.r2 = getelementptr ptr, ptr %tj.gc.roots, i64 2\n  store ptr %b, ptr %tj.gc.r2\n  br label %no\nno:\n  %v1 = load ptr, ptr %local\n  %tj.gc.r3 = getelementptr ptr, ptr %tj.gc.roots, i64 3\n  store ptr %v1, ptr %tj.gc.r3\n"
	got, n := compactLocalRoots(allocas, body)
	if n != 2 || !strings.Contains(got, "%tj.gc.r2 = getelementptr ptr, ptr %tj.gc.roots, i64 0") || !strings.Contains(got, "%tj.gc.r3 = getelementptr ptr, ptr %tj.gc.roots, i64 1") {
		t.Fatalf("%d %s", n, got)
	}
	for _, extra := range []string{"  call void @unknown(ptr %local)\n", "  store ptr %local, ptr %shared\n", "  %alias = getelementptr ptr, ptr %local, i64 0\n"} {
		_, n := compactLocalRoots(allocas, body+extra)
		if n != 3 {
			t.Fatalf("unexpected coalescing with %s", extra)
		}
	}
}
