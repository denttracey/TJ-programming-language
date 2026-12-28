package ir

import (
	"strings"
	"testing"
)

func TestIntegerBoxForwards(t *testing.T) {
	f := New("forward", []Type{Int}, Int)
	good := f.Emit(0, BoxType(Int), Box, "", 0)
	f.Emit(0, Void, Root, "", good)
	_ = f.Emit(0, Int, Unbox, "", good)
	escaped := f.Emit(0, BoxType(Int), Box, "", 0)
	f.Emit(0, Void, Root, "", escaped)
	wide := f.Emit(0, Any, Widen, "", escaped)
	_ = f.Emit(0, Int, Unbox, "", escaped)
	f.Signature = NewSignature([]Type{Int}, Any)
	f.Blocks[0].End = Terminator{Kind: "ret", Value: wide}
	forwards := f.integerBoxForwards()
	if src, ok := forwards[good]; !ok || src != 0 {
		t.Fatal("nonescaping integer was not forwarded")
	}
	if _, ok := forwards[escaped]; ok {
		t.Fatal("escaping integer was forwarded")
	}
}

func TestIntegerForwardLowering(t *testing.T) {
	t.Setenv("TJ_COMPILER_INT_BOX_FORWARD", "1")
	f := New("forward", []Type{Int}, Int)
	box := f.Emit(0, BoxType(Int), Box, "", 0)
	f.Emit(0, Void, Root, "", box)
	v := f.Emit(0, Int, Unbox, "", box)
	f.Emit(0, Void, RootClear, "", box)
	f.Blocks[0].End = Terminator{Kind: "ret", Value: v}
	body, err := f.LowerRetainedBody()
	if err != nil {
		t.Fatal(err)
	}
	text := body.String()
	if strings.Contains(text, "@tj_int(") || strings.Contains(text, "@tj_unbox_int(") ||
		!strings.Contains(text, "add i64 %arg0, 0") || !strings.Contains(text, "@tj_gc_poll(") {
		t.Fatal(text)
	}
}

func TestOmitIntegerRootSlotsPreservesSharedSlots(t *testing.T) {
	f := New("slots", []Type{Int, String}, Int)
	box := f.Emit(0, BoxType(Int), Box, "", 0)
	f.Emit(0, Void, Root, "", box)
	f.Emit(0, Void, Root, "", 1)
	f.Emit(0, Void, RootSlot, "")
	slots, count := f.omitIntegerRootSlots([]int{0, 0, 1}, 2, map[ValueID]ValueID{box: 0})
	if count != 2 || slots[0] != 0 || slots[1] != 0 || slots[2] != 1 {
		t.Fatalf("shared slot lost: %v, %d", slots, count)
	}
	slots, count = f.omitIntegerRootSlots([]int{0, 1, 1}, 2, map[ValueID]ValueID{box: 0})
	if count != 1 || slots[0] != -1 || slots[1] != 0 || slots[2] != 0 {
		t.Fatalf("unused slot retained: %v, %d", slots, count)
	}
}

func TestIntegerWidenForwardAndEscape(t *testing.T) {
	f := New("widen", []Type{Int}, Int)
	box := f.Emit(0, BoxType(Int), Box, "", 0)
	f.Emit(0, Void, Root, "", box)
	wide := f.Emit(0, Any, Widen, "", box)
	f.Emit(0, Void, Root, "", wide)
	f.Emit(0, Int, Unbox, "", wide)
	f.Blocks[0].End = Terminator{Kind: "ret", Value: 0}
	x := f.integerBoxForwards()
	if x[box] != 0 || x[wide] != 0 || len(x) != 2 {
		t.Fatalf("missing forwarded aliases: %v", x)
	}
	f.Emit(0, Any, Widen, "", wide)
	f.Signature = NewSignature([]Type{Int}, Any)
	f.Blocks[0].End = Terminator{Kind: "ret", Value: f.Next - 1}
	if len(f.integerBoxForwards()) != 0 {
		t.Fatal("escaped widened alias was forwarded")
	}
}

func TestWidenRootLifetime(t *testing.T) {
	for _, early := range []bool{false, true} {
		f := New("roots", nil, Int)
		src := f.Emit(0, String, StringNew, "hello")
		f.Emit(0, Void, Root, "", src)
		alias := f.Emit(0, Any, Widen, "", src)
		f.Emit(0, Void, Root, "", alias)
		if early {
			f.Emit(0, Void, RootClear, "", src)
		}
		f.Emit(0, Void, RootClear, "", alias)
		if !early {
			f.Emit(0, Void, RootClear, "", src)
		}
		x := f.redundantWidenRoots(nil)
		_, found := x[alias]
		if found == early {
			t.Fatalf("early=%v, roots=%v", early, x)
		}
	}
}
