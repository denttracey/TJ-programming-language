package tj

import (
	"strings"
	"testing"
)

func TestRestrictedScalarRoundTrip(t *testing.T) {
	base := "  %v1 = call ptr @tj_bool(i32 %x)\n  %tj.gc.r0 = getelementptr ptr, ptr %tj.gc.roots, i64 0\n  store ptr %v1, ptr %tj.gc.r0\n  call void @tj_gc_poll()\n  %v2 = call i1 @tj_truth(ptr %v1)\n  call void @tj_gc_poll()\n"
	got := scalarRoundTrip(base)
	if strings.Contains(got, "@tj_bool(") || !strings.Contains(got, "icmp ne i32 %x, 0") || strings.Count(got, "@tj_gc_poll()") != 2 {
		t.Fatal(got)
	}
	for _, tail := range []string{"  ret ptr %v1\n", "  store ptr %v1, ptr %shared\n", "  call void @unknown(ptr %v1)\n", "other:\n  %v3 = call i1 @tj_truth(ptr %v1)\n"} {
		s := base + tail
		if scalarRoundTrip(s) != s {
			t.Fatalf("unsafe candidate accepted: %s", tail)
		}
	}
	if collision := base + "  %v10 = add i64 1, 2\n"; scalarRoundTrip(collision) != got+"  %v10 = add i64 1, 2\n" {
		t.Fatal("unrelated LLVM identifier blocked scalar replacement")
	}
	for _, replacement := range []string{"call i1 @unknown(ptr %v1)", "call i64 @tj_unbox_int(ptr %v1)"} {
		s := strings.Replace(base, "call i1 @tj_truth(ptr %v1)", replacement, 1)
		if scalarRoundTrip(s) != s {
			t.Fatal("unknown or mismatched consumer accepted")
		}
	}
}
