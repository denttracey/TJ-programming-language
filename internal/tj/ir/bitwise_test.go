package ir

import (
	"strings"
	"testing"
)

func TestBitwiseIRVerification(t *testing.T) {
	for _, op := range []Op{BitAnd, BitOr, BitXor, Shl, AShr} {
		t.Run(op.String(), func(t *testing.T) {
			f := New("bits", []Type{Int, Int}, Int)
			v := f.Emit(0, Int, op, "", 0, 1)
			f.Blocks[0].End = Terminator{Kind: "ret", Value: v}
			body, err := f.LowerRetainedBody()
			if err != nil || !strings.Contains(body.String(), " = "+op.String()+" i64 ") {
				t.Fatalf("lower %v %v", body, err)
			}
			if (op == Shl || op == AShr) && !strings.Contains(body.String(), "and i64 %arg1, 63") {
				t.Fatal("unmasked raw shift")
			}
			for _, typ := range []Type{Bool, Float} {
				bad := New("bad", []Type{typ, typ}, typ)
				r := bad.Emit(0, typ, op, "", 0, 1)
				bad.Blocks[0].End = Terminator{Kind: "ret", Value: r}
				if err := bad.VerifyFast(); err == nil {
					t.Fatalf("accepted %s on %s", op, typ)
				}
			}
		})
	}
}
