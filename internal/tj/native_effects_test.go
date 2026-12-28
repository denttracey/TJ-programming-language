package tj

import (
	"strings"
	"testing"
)

func TestNativeExceptionEffectFixedPoint(t *testing.T) {
	ir := `define i64 @safeA() {
  %a = call i64 @safeB()
  ret i64 %a
}
define i64 @safeB() {
  call void @tj_gc_poll()
  %b = call i64 @safeA()
  ret i64 %b
}
define i64 @unsafeA() {
  %a = call i64 @unsafeB()
  ret i64 %a
}
define i64 @unsafeB() {
  %b = call i64 @unsafeA()
  %v = call i64 @unknown_external()
  ret i64 %v
}
define ptr @indirect(ptr %f) {
  %r = call ptr %f()
  ret ptr %r
}`
	got := nativeFunctionEffects(strings.Split(ir, "\n"))
	for _, name := range []string{"safeA", "safeB"} {
		if got[name] {
			t.Errorf("%s incorrectly fallible", name)
		}
	}
	for _, name := range []string{"unsafeA", "unsafeB", "indirect"} {
		if !got[name] {
			t.Errorf("%s incorrectly no-throw", name)
		}
	}
	output := nativeErrorEdges(ir)
	if strings.Count(output, "tj.error.propagate:") != 3 {
		t.Fatalf("unexpected propagation edge count: %s", output)
	}
}
