package ir

import (
	"strings"
	"testing"
)

func TestBorrowBoxPromotion(t *testing.T) {
	f := New("caller", []Type{Int}, Bool)
	f.Signatures = map[string]Signature{"reader": NewSignature([]Type{Any, Any}, Bool)}
	boxed := f.Emit(0, BoxType(Int), Box, "", 0)
	f.Emit(0, Void, Root, "", boxed)
	widened := f.Emit(0, Any, Widen, "", boxed)
	f.Emit(0, Void, Root, "", widened)
	result := f.Emit(0, Bool, Call, "reader", widened, widened)
	f.Blocks[0].End = Terminator{Kind: "ret", Value: result}
	candidates := f.BorrowBoxes()
	if len(candidates) != 1 || len(candidates[0].Dependencies) != 2 {
		t.Fatalf("bad candidates: %+v", candidates)
	}
	for _, both := range []bool{false, true} {
		body, err := f.LowerRetainedBody()
		if err != nil {
			t.Fatal(err)
		}
		got := body.PromoteBorrowBoxes(candidates, map[BorrowDependency]bool{{"tj_fn_reader", 0}: true, {"tj_fn_reader", 1}: both})
		if (got == 1) != both {
			t.Fatalf("promotion count=%d, both=%v", got, both)
		}
		if err = body.Verify(); err != nil {
			t.Fatal(err)
		}
		if strings.Contains(body.String(), "call void @tj_scalar_stack_int(") != both {
			t.Fatal("incorrect target transform")
		}
		if _, err = PackTargetBody(body); err != nil {
			t.Fatal(err)
		}
	}
	f.Signature = NewSignature(f.Params(), Any)
	f.Blocks[0].End = Terminator{Kind: "ret", Value: widened}
	if len(f.BorrowBoxes()) != 0 {
		t.Fatal("returned alias promoted")
	}
}

func TestBorrowBoxThroughPrivateSlot(t *testing.T) {
	f := New("slotcaller", []Type{Int}, Bool)
	f.Signatures = map[string]Signature{"read": NewSignature([]Type{Any}, Bool)}
	slot := f.Emit(0, RootSlotType(Any), RootSlot, "")
	box := f.Emit(0, BoxType(Int), Box, "", 0)
	f.Emit(0, Void, Root, "", box)
	w := f.Emit(0, Any, Widen, "", box)
	f.Emit(0, Void, Root, "", w)
	f.Emit(0, Void, RootStore, "", slot, w)
	v := f.Emit(0, Any, RootLoad, "", slot)
	f.Emit(0, Void, Root, "", v)
	r := f.Emit(0, Bool, Call, "read", v)
	f.Blocks[0].End = Terminator{Kind: "ret", Value: r}
	if _, err := f.Verify(); err != nil {
		t.Fatal(err)
	}
	got := f.BorrowBoxes()
	if len(got) != 1 || len(got[0].Dependencies) != 1 {
		t.Fatalf("slot borrow not detected: %+v", got)
	}
	f.Signature = NewSignature(f.Params(), Any)
	f.Blocks[0].End = Terminator{Kind: "ret", Value: v}
	if len(f.BorrowBoxes()) != 0 {
		t.Fatal("escaping private slot promoted")
	}
}
