package ir

import "testing"

func TestNativeOutputOwnership(t *testing.T) {
	for _, kind := range []string{"valid", "unwritten", "ordinary", "read-output", "alias", "wrong-slot", "nonlocal"} {
		t.Run(kind, func(t *testing.T) {
			name := nativeAggregatePrefix + "test"
			typ := NativeOutputType(Int)
			if kind == "ordinary" {
				name = "ordinary"
			}
			f := New(name, []Type{Int, typ}, Int)
			if kind != "unwritten" {
				f.Emit(0, Void, Store, "", 1, 0)
			}
			if kind == "read-output" {
				f.Emit(0, Int, Load, "", 1)
			}
			if kind == "alias" || kind == "wrong-slot" || kind == "nonlocal" {
				target := nativeAggregatePrefix + "callee"
				f.Signatures = map[string]Signature{target: NewSignature([]Type{typ, typ}, Int)}
				var a, b ValueID
				if kind == "wrong-slot" {
					a = f.Emit(0, StackType(Int), Alloca, "")
				} else {
					a = f.Emit(0, typ, Alloca, "")
				}
				b = f.Emit(0, typ, Alloca, "")
				if kind == "alias" {
					b = a
				}
				if kind == "nonlocal" {
					a = 1
				}
				f.Emit(0, Int, Call, target, a, b)
			}
			f.Blocks[0].End = Terminator{Kind: "ret", Value: 0}
			_, err := f.Verify()
			if (err == nil) != (kind == "valid") {
				t.Fatalf("%s: %v", kind, err)
			}
		})
	}
}

func TestNativeAliasConflictUsesPublishedPlan(t *testing.T) {
	clone := &Function{nativeMutations: []int{0}}
	alias := []virtualRef{{virtualAggregate, 3}, {virtualScalar, 3}, {virtualAggregate, 3}}
	distinct := []virtualRef{{virtualAggregate, 3}, {virtualAggregate, 4}}
	if !nativeAliasConflict(clone, alias) || nativeAliasConflict(clone, distinct) {
		t.Fatal("mutable aggregate alias proof failed")
	}
	if nativeAliasConflict(nil, alias) || nativeAliasConflict(&Function{}, alias) {
		t.Fatal("immutable or absent clone should not require alias checks")
	}
}
