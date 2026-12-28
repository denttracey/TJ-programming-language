package ir

import (
	"fmt"
	"strings"
)

// TargetTape stores the same numeric target kinds and field order as native TJ.
// A function's verified retained body is released after packing. No textual
// LLVM instructions are parsed or kept in the tape.
type TargetTape struct {
	kinds  []uint8
	starts []uint32
	fields []uint32
	pool   []string
}

func PackTargetBody(body *TargetBody) (*TargetTape, error) {
	if err := body.Verify(); err != nil {
		return nil, err
	}
	t := &TargetTape{kinds: make([]uint8, 0, len(body.Records)), starts: make([]uint32, 0, len(body.Records)+1)}
	ids := map[string]uint32{}
	var scratch []string
	for _, record := range body.Records {
		r := record.canonicalInto(scratch)
		if record.Kind == TargetCall || record.Kind == TargetPhi || record.Kind == TargetLabel {
			scratch = r.fields
		}
		if uint64(len(t.fields))+uint64(len(r.fields)) >= 1<<32 {
			return nil, fmt.Errorf("retained target operand arena overflow")
		}
		t.kinds = append(t.kinds, uint8(r.kind))
		t.starts = append(t.starts, uint32(len(t.fields)))
		for _, field := range r.fields {
			id, ok := ids[field]
			if !ok {
				if uint64(len(t.pool)) >= 1<<32 {
					return nil, fmt.Errorf("retained target string arena overflow")
				}
				id = uint32(len(t.pool))
				ids[field] = id
				t.pool = append(t.pool, field)
			}
			t.fields = append(t.fields, id)
		}
	}
	t.starts = append(t.starts, uint32(len(t.fields)))
	return t, nil
}
func (t *TargetTape) Render(w *strings.Builder) {
	var fields []string
	for i, k := range t.kinds {
		fields = fields[:0]
		for _, id := range t.fields[t.starts[i]:t.starts[i+1]] {
			fields = append(fields, t.pool[id])
		}
		canonicalTarget{int(k), fields}.render(w, nil)
	}
}
func (t *TargetTape) Counts() (records, operands, strings int) {
	return len(t.kinds), len(t.fields), len(t.pool)
}
