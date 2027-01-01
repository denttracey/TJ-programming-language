package ir

import (
	"strings"
	"testing"
)

func TestImmutableFusionVerifier(t *testing.T) {
	for _, tc := range []struct {
		name   string
		result Type
		args   []Type
	}{
		{"bufferExtendSlice", BoxType(Bool), []Type{ByteArray, Bytes, Int, Int}},
		{"sliceDecode", String, []Type{Bytes, Int, Int}},
		{"concat3String", String, []Type{String, String, String}},
		{"concat3Bytes", Bytes, []Type{Bytes, Bytes, Bytes}},
	} {
		if !VerifyRawPacked(tc.name, tc.result, tc.args) {
			t.Fatalf("rejected %s", tc.name)
		}
		if VerifyRawPacked(tc.name, Any, tc.args) || VerifyRawPacked(tc.name, tc.result, tc.args[:len(tc.args)-1]) {
			t.Fatalf("accepted invalid %s", tc.name)
		}
		bad := append([]Type(nil), tc.args...)
		bad[0] = Any
		if VerifyRawPacked(tc.name, tc.result, bad) {
			t.Fatalf("accepted unproven %s", tc.name)
		}
	}
}

func TestFixedStackArrayConstantBounds(t *testing.T) {
	for _, literal := range []string{"0", "1", "2", "-1", "9223372036854775807", "dynamic"} {
		f := New("constant_bounds", []Type{Int}, Int)
		first := f.Emit(0, Int, Const, "10")
		second := f.Emit(0, Int, Const, "20")
		arr := f.Emit(0, StackArrayType(Int, 2), StackArrayNew, "", first, second)
		index := ValueID(0)
		if literal != "dynamic" {
			index = f.Emit(0, Int, Const, literal)
		}
		f.Emit(0, Void, StackArrayWrite, "", arr, index, first)
		value := f.Emit(0, Int, StackArrayRead, "", arr, index)
		f.Blocks[0].End = Terminator{Kind: "ret", Value: value}
		ll, err := f.LowerExecutableBody()
		if err != nil {
			t.Fatal(err)
		}
		want := 2
		if literal == "0" || literal == "1" {
			want = 0
		}
		if got := strings.Count(ll, "@tj_check_array_bounds("); got != want {
			t.Fatalf("index %s: want %d guards, got %d\n%s", literal, want, got, ll)
		}
	}
}
