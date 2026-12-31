package ir

import (
	"strings"
	"testing"
)

func TestUnsignedPhysicalWidths(t *testing.T) {
	for _, typ := range []Type{UInt8, UInt16, UInt32, UInt64} {
		f := New("unsigned", []Type{typ, typ}, typ)
		v := f.Emit(0, typ, FixedBinary, "/", 0, 1)
		w := f.Emit(0, typ, FixedBinary, ">>", v, 1)
		f.Blocks[0].End = Terminator{Kind: "ret", Value: w}
		if _, err := f.Verify(); err != nil {
			t.Fatal(err)
		}
		body, err := f.LowerBody()
		if err != nil || !strings.Contains(body, "udiv "+string(LLVMType(typ))) || !strings.Contains(body, "lshr "+string(LLVMType(typ))) {
			t.Fatalf("%s: %v\n%s", typ, err, body)
		}
	}
}
func TestUnsignedRejectInvalidIR(t *testing.T) {
	for _, c := range []struct {
		typ     Type
		op      Op
		literal string
		args    []ValueID
	}{
		{UInt8, Const, "256", nil},
		{UInt64, Const, "18446744073709551616", nil},
		{UInt8, Const, "-1", nil},
		{UInt8, FixedBinary, "+", []ValueID{0, 1}},
		{UInt8, Add, "", []ValueID{0, 0}},
		{UInt8, IntegerCast, "", []ValueID{2}},
	} {
		f := New("invalid", []Type{UInt8, UInt16, Bool}, c.typ)
		v := f.Emit(0, c.typ, c.op, c.literal, c.args...)
		f.Blocks[0].End = Terminator{Kind: "ret", Value: v}
		if _, err := f.Verify(); err == nil {
			t.Fatalf("accepted %+v", c)
		}
	}
}

func TestSignedPhysicalWidths(t *testing.T) {
	for _, typ := range []Type{SInt8, SInt16, SInt32} {
		f := New("signed", []Type{typ, typ}, Int)
		v := f.Emit(0, typ, FixedBinary, "/", 0, 1)
		w := f.Emit(0, typ, FixedBinary, ">>", v, 1)
		result := f.Emit(0, Int, IntegerCast, "", w)
		f.Blocks[0].End = Terminator{Kind: "ret", Value: result}
		if _, err := f.Verify(); err != nil {
			t.Fatal(err)
		}
		body, err := f.LowerBody()
		width := string(LLVMType(typ))
		for _, needle := range []string{"sdiv " + width, "ashr " + width, "sext " + width, ".overflow", "select i1"} {
			if err != nil || !strings.Contains(body, needle) {
				t.Fatalf("%s missing %q: %v\n%s", typ, needle, err, body)
			}
		}
	}
}

func TestSignedRejectInvalidIR(t *testing.T) {
	for _, c := range []struct {
		typ     Type
		op      Op
		literal string
		args    []ValueID
	}{
		{SInt8, Const, "128", nil},
		{SInt8, Const, "-129", nil},
		{SInt16, Const, "32768", nil},
		{SInt32, Const, "-2147483649", nil},
		{SInt8, FixedBinary, "+", []ValueID{0, 1}},
		{SInt8, FixedBinary, "+", []ValueID{0, 2}},
		{SInt8, Add, "", []ValueID{0, 0}},
		{SInt8, IntegerCast, "", []ValueID{3}},
	} {
		f := New("invalid", []Type{SInt8, UInt8, SInt16, Bool}, c.typ)
		v := f.Emit(0, c.typ, c.op, c.literal, c.args...)
		f.Blocks[0].End = Terminator{Kind: "ret", Value: v}
		if _, err := f.Verify(); err == nil {
			t.Fatalf("accepted %+v", c)
		}
	}
}
