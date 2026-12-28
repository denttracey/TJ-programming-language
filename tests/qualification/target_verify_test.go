package qualification

import (
	"testing"
	"tjlang/internal/tj/ir"
)

func TestRetainedPhiPredecessors(t *testing.T) {
	b := &ir.TargetBody{Retained: true}
	b.Cond("%arg0", "left", "right")
	b.Label("left")
	b.Br("join")
	b.Label("right")
	b.Br("join")
	b.Label("join")
	b.Phi("%r", "i64", []ir.TargetArg{{"left", "1"}, {"right", "2"}})
	b.Ret("i64", "%r")
	if err := b.Verify(); err != nil {
		t.Fatal(err)
	}
	phi := &b.Records[len(b.Records)-2]
	phi.Args[1].Type = "entry"
	if b.Verify() == nil {
		t.Fatal("nonpredecessor phi accepted")
	}
	phi.Args[1].Type = "left"
	if b.Verify() == nil {
		t.Fatal("duplicate phi accepted")
	}
	phi.Args = phi.Args[:1]
	if b.Verify() == nil {
		t.Fatal("missing predecessor accepted")
	}
}

func TestRetainedWriterGuards(t *testing.T) {
	for _, tc := range []struct {
		name  string
		calls []string
		valid bool
	}{
		{"balanced", []string{"tj_rt_lock", "tj_report_error", "tj_rt_unlock"}, true},
		{"orphan", []string{"tj_rt_unlock"}, false},
		{"nested", []string{"tj_rt_lock", "tj_rt_lock", "tj_report_error", "tj_rt_unlock", "tj_rt_unlock"}, false},
		{"open", []string{"tj_rt_lock", "tj_report_error"}, false},
		{"empty", []string{"tj_rt_lock", "tj_rt_unlock"}, false},
		{"poll", []string{"tj_rt_lock", "tj_gc_poll", "tj_rt_unlock"}, false},
		{"multiple", []string{"tj_rt_lock", "tj_report_error", "tj_report_error", "tj_rt_unlock"}, false},
		{"user", []string{"tj_rt_lock", "tj_fn_f", "tj_rt_unlock"}, false},
	} {
		t.Run(tc.name, func(t *testing.T) {
			b := &ir.TargetBody{Retained: true}
			for _, name := range tc.calls {
				b.Call("", "void", name)
			}
			b.Ret("void", "")
			if err := b.Verify(); (err == nil) != tc.valid {
				t.Fatalf("unexpected verification result: %v", err)
			}
		})
	}
}
