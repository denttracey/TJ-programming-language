package tj

import (
	"fmt"
	"os"
	"slices"
	"strings"

	"tjlang/internal/tj/ir"
	"tjlang/internal/tj/knob"
)

type retainedFunction struct {
	name, result string
	params       []ir.TargetArg
	internal     bool
	body         *ir.TargetBody
	tape         *ir.TargetTape
	borrow       []ir.BorrowFact
	boxes        []ir.BorrowBox
}
type retainedModule struct{ functions []retainedFunction }

func (m *retainedModule) add(name, result string, sf *ir.Function, internal bool) error {
	b, e := sf.LowerRetainedBody()
	if e != nil {
		return e
	}
	if ir.FixedWidth(sf.Result()) > 0 {
		result = string(ir.LLVMType(sf.Result()))
	}
	f := retainedFunction{name: name, result: result, internal: internal, body: b, borrow: sf.BorrowFacts(), boxes: sf.BorrowBoxes()}
	for i, t := range sf.Params() {
		f.params = append(f.params, ir.TargetArg{Type: string(ir.LLVMType(t)), Value: fmt.Sprintf("%%arg%d", i)})
	}
	m.functions = append(m.functions, f)
	return nil
}
func (m *retainedModule) entry(entryName string) {
	b := &ir.TargetBody{Retained: true}
	b.Call("", "void", "tj_set_args", ir.TargetArg{Type: "i32", Value: "%argc"}, ir.TargetArg{Type: "ptr", Value: "%argv"})
	b.RootFrame(1)
	if entryName != "" {
		b.Call("%entry.result", "ptr", "tj_fn_"+entryName)
		b.RootValue("%entry.result")
		b.Call("", "void", "tj_gc_poll")
		b.Call("%main.has_error", "i1", "tj_has_error")
		b.Cond("%main.has_error", "main.error", "main.done")
		b.Label("main.error")
		b.Call("", "void", "tj_report_error")
		b.Call("", "void", "tj_gc_leave", ir.TargetArg{Type: "ptr", Value: "%sir.gc.frame"})
		b.Ret("i32", "1")
		b.Label("main.done")
	}
	b.Call("", "void", "tj_gc_leave", ir.TargetArg{Type: "ptr", Value: "%sir.gc.frame"})
	b.Ret("i32", "0")
	m.functions = append(m.functions, retainedFunction{name: "main", result: "i32", params: []ir.TargetArg{{Type: "i32", Value: "%argc"}, {Type: "ptr", Value: "%argv"}}, body: b})
}
func retainedThrows(name string) bool { v, ok := builtinFallibility[name]; return !ok || v }
func (m *retainedModule) serialize(cfg CompilerConfig, compiler bool) (string, error) {
	defs := map[string]int{}
	symbols := map[string]bool{}
	nrecords, ncalls := 0, 0
	parallel := cfg.UnifiedRuntime
	for i, f := range m.functions {
		if _, ok := defs[f.name]; ok {
			return "", fmt.Errorf("duplicate retained function %s", f.name)
		}
		defs[f.name] = i
		if e := f.body.Verify(); e != nil {
			return "", fmt.Errorf("retained %s: %w", f.name, e)
		}
		for _, r := range f.body.Records {
			nrecords++
			if r.Kind == ir.TargetCall {
				symbols[r.Target] = true
				ncalls++
				if r.Target == "tj_task_spawn" || strings.HasPrefix(r.Target, "tj_sync_") {
					parallel = true
				}
			}
		}
	}
	// Derive whole-module noncapture summaries before rendering. These are
	// qualification facts, not yet a general stack-promotion proof.
	if cfg.Escape || strictGate(knob.CompilerFinalTrace) || strictGate(knob.CompilerRequireUnified) {
		facts := make(map[string][]ir.BorrowFact, len(m.functions))
		for _, f := range m.functions {
			facts[f.name] = f.borrow
		}
		resolved := ir.ResolveBorrowFacts(facts)
		safe := 0
		for _, ok := range resolved {
			if ok {
				safe++
			}
		}
		if knob.CompilerFinalTrace.Get() == "1" {
			fmt.Fprintf(os.Stderr, "TJ retained borrow summaries parameters=%d noncapture=%d\n", len(resolved), safe)
		}
		if cfg.Escape && cfg.StackBoxes && knob.CompilerRetainedStackBoxes.Get() != "0" {
			promoted := 0
			for _, f := range m.functions {
				promoted += f.body.PromoteBorrowBoxes(f.boxes, resolved)
			}
			if knob.CompilerFinalTrace.Get() == "1" {
				fmt.Fprintf(os.Stderr, "TJ retained stack boxes promoted=%d\n", promoted)
			}
		}
	}
	effects := make([]bool, len(m.functions))
	reverse := make([][]int, len(m.functions))
	queue := make([]int, 0, len(m.functions))
	// One numeric generation table replaces per-function map allocation.
	seen := make([]int, len(m.functions))
	for i, f := range m.functions {
		for _, r := range f.body.Records {
			if r.Kind != ir.TargetCall {
				continue
			}
			if d, ok := defs[r.Target]; ok {
				if seen[d] != i+1 {
					reverse[d] = append(reverse[d], i)
					seen[d] = i + 1
				}
			} else if retainedThrows(r.Target) && !effects[i] {
				effects[i] = true
				queue = append(queue, i)
			}
		}
	}
	for h := 0; h < len(queue); h++ {
		for _, i := range reverse[queue[h]] {
			if !effects[i] {
				effects[i] = true
				queue = append(queue, i)
			}
		}
	}
	effect := func(target string) bool {
		if i, ok := defs[target]; ok {
			return effects[i]
		}
		return retainedThrows(target)
	}
	decls := map[string][]string{}
	var declOrder [][]string
	addDecl := func(d []string) error {
		if prev, ok := decls[d[0]]; ok {
			if !slices.Equal(prev, d[1:]) {
				return fmt.Errorf("conflicting ABI declaration %s", d[0])
			}
			return nil
		}
		decls[d[0]] = d[1:]
		declOrder = append(declOrder, d)
		return nil
	}
	for _, table := range [][][]string{retainedRootDecls, {{"tj_check_array_bounds", "void", "i64", "i64"}}, retainedCoreDecls, builtinLLVMDeclarationRecords} {
		for _, d := range table {
			if (d[0] == "tj_compiler_ir_stream" || d[0] == "tj_compiler_ir_format" || d[0] == "tj_compiler_packed_append_row" || d[0] == "tj_compiler_packed_copy" || d[0] == "tj_compiler_packed_row_field" || d[0] == "tj_compiler_packed_operand") && !symbols[d[0]] {
				continue
			}
			if e := addDecl(d); e != nil {
				return "", e
			}
		}
	}
	for _, d := range [][]string{{"tj_compiler_format_span_raw", "ptr", "ptr", "i64", "i64", "ptr", "ptr"}, {"tj_compiler_ir_format_raw", "ptr", "ptr", "i64", "i64", "ptr", "ptr"}, {"tj_compiler_string_byte_len_raw", "i64", "ptr"}, {"tj_compiler_string_byte_at_raw", "i64", "ptr", "i64"}, {"tj_compiler_packed_append_row_raw", "i64", "ptr", "i64", "i64", "i64", "i64", "i64", "i64", "i64"}, {"tj_compiler_packed_copy_raw", "i64", "ptr", "ptr", "i64", "i64"}, {"tj_compiler_packed_row_field_raw", "i64", "ptr", "i64", "i64"}, {"tj_compiler_packed_operand_raw", "i64", "ptr", "ptr", "i64", "i64", "i64"}, {"tj_compiler_packed_get_raw_i64", "i64", "ptr", "i64"}, {"tj_compiler_packed_push_raw", "ptr", "ptr", "i64"}, {"tj_compiler_packed_set_raw", "ptr", "ptr", "i64", "i64"}, {"tj_compiler_packed_cfg_raw", "i64", "ptr", "ptr", "ptr", "ptr", "ptr"}, {"tj_compiler_packed_def_at_raw", "i64", "ptr", "ptr", "ptr", "i64", "i64", "i64"}, {"tj_compiler_packed_index_block_raw", "i64", "ptr", "ptr", "ptr", "i64"}, {"tj_compiler_packed_remap_raw", "i64", "ptr", "ptr", "ptr", "i64", "i64"}, {"tj_compiler_packed_span_get_raw", "i64", "ptr", "i64", "i64", "i64"}, {"tj_compiler_packed_validate_rows_raw", "i64", "ptr", "ptr", "i64"}, {"tj_compiler_packed_fill_raw", "i64", "ptr", "i64", "i64"}, {"tj_monotonic_millis_raw", "i64"}, {"tj_len_raw", "i64", "ptr"}, {"tj_sequence_len_raw", "i64", "ptr"}, {"tj_buffer_length_raw", "i64", "ptr"}, {"tj_buffer_reserve_raw", "ptr", "ptr", "i64"}, {"tj_buffer_append_raw", "ptr", "ptr", "i64"}, {"tj_buffer_consume_raw", "ptr", "ptr", "i64"}, {"tj_buffer_read_at_raw", "ptr", "ptr", "i64", "i64"}, {"tj_buffer_write_at_raw", "ptr", "ptr", "i64", "ptr"}, {"tj_buffer_extend_range_raw", "ptr", "ptr", "ptr", "i64", "i64"}, {"tj_buffer_extend_slice_raw", "ptr", "ptr", "ptr", "i64", "i64"}, {"tj_bytes_slice_decode_raw", "ptr", "ptr", "i64", "i64"}, {"tj_string_concat3", "ptr", "ptr", "ptr", "ptr"}, {"tj_bytes_concat3", "ptr", "ptr", "ptr", "ptr"}, {"tj_map_has_int_raw", "ptr", "ptr", "i64"}, {"tj_map_get_int_raw", "i64", "ptr", "i64", "i64"}, {"tj_map_get_string_int_raw", "i64", "ptr", "ptr", "i64"}} {
		if symbols[d[0]] {
			if e := addDecl(d); e != nil {
				return "", e
			}
		}
	}
	for _, d := range [][]string{{"tj_array_index_ref_raw", "ptr", "ptr", "i64"}, {"tj_array_set_ref_raw", "void", "ptr", "i64", "ptr"}, {"tj_array_int_fixed", "ptr", "i32", "ptr"}, {"tj_array_index_int_raw", "i64", "ptr", "i64"}, {"tj_array_set_int_raw", "void", "ptr", "i64", "i64"}, {"tj_array_float_fixed", "ptr", "i32", "ptr"}, {"tj_array_index_float_raw", "double", "ptr", "i64"}, {"tj_array_set_float_raw", "void", "ptr", "i64", "double"}, {"tj_array_bool_fixed", "ptr", "i32", "ptr"}, {"tj_array_index_bool_raw", "i1", "ptr", "i64"}, {"tj_array_set_bool_raw", "void", "ptr", "i64", "i1"}} {
		if symbols[d[0]] {
			if e := addDecl(d); e != nil {
				return "", e
			}
		}
	}
	for _, d := range [][]string{{"tj_array_push_int_raw", "ptr", "ptr", "i64"}, {"tj_array_push_float_raw", "ptr", "ptr", "double"}, {"tj_array_push_bool_raw", "ptr", "ptr", "i1"}} {
		if symbols[d[0]] {
			if e := addDecl(d); e != nil {
				return "", e
			}
		}
	}
	fastSetting := knob.CompilerFastWriter.Get()
	fast := fastSetting == "1" || (compiler && fastSetting != "0")
	enable := "tj_parallel_enable"
	if compiler {
		enable = "tj_compiler_parallel_enable"
	}
	if parallel {
		for _, d := range retainedParallelDecls {
			if d[0] == "tj_parallel_enable" {
				d = []string{enable, "void"}
			}
			if e := addDecl(d); e != nil {
				return "", e
			}
		}
		if fast {
			for _, d := range retainedFastParallelDecls {
				if e := addDecl(d); e != nil {
					return "", e
				}
			}
		}
	}
	// Build and verify complete target bodies before producing any LLVM text.
	// Runtime wrappers, exception edges and phi repairs are ordinary retained
	// instructions, not embedded formatted code.
	final := make([]retainedFunction, 0, len(m.functions))
	call := func(out *ir.TargetBody, r ir.TargetRecord) {
		lock := false
		if parallel && parallelRuntimeSymbol(r.Target) && !(compiler && fast && compilerWriterFreeSymbol(r.Target)) {
			if mapped := parallelObjectSymbol(r.Target, fast); mapped != "" {
				r.Target = mapped
			} else {
				lock = true
			}
		}
		if lock {
			out.Call("", "void", "tj_rt_lock")
		}
		out.Records = append(out.Records, r)
		if lock {
			out.Call("", "void", "tj_rt_unlock")
		}
	}
	var insertScratch []bool
	edges := make(map[string]string)
	for fi, f := range m.functions {
		// Determine local catch coverage by backward scan of the record stream.
		// A following pending-error check before another fallible call or edge
		// means the source already supplied its own error control flow.
		records := f.body.Records
		checked := false
		if cap(insertScratch) < len(records) {
			insertScratch = make([]bool, len(records))
		} else {
			insertScratch = insertScratch[:len(records)]
			clear(insertScratch)
		}
		insert := insertScratch
		for j := len(records) - 1; j >= 0; j-- {
			r := records[j]
			if r.Kind == ir.TargetLabel || r.Terminator() {
				checked = false
			}
			if r.Kind == ir.TargetCall {
				if r.Target == "tj_has_error" {
					checked = true
				} else if retainedThrows(r.Target) {
					insert[j] = effect(r.Target) && !checked
					checked = false
				}
			}
		}
		// Remap phi predecessors to the last error continuation in each block.
		clear(edges)
		block := "entry"
		count := 0
		scalarPoll := parallel && f.body.ScalarPollLeaf
		cleanup := ""
		for j, r := range records {
			if r.Kind == ir.TargetLabel {
				block = r.Target
			}
			if r.ScalarLeave() {
				cleanup = "scalar"
			}
			if r.Kind == ir.TargetCall && r.Target == "tj_gc_leave" {
				if scalarPoll {
					cleanup = "scalar"
				} else {
					cleanup = "gc"
				}
			}
			if insert[j] {
				count++
				edges[block] = fmt.Sprintf("tj.error.cont.%d", count)
			}
		}
		out := &ir.TargetBody{Retained: true, Records: make([]ir.TargetRecord, 0, len(records)+count*3+8)}
		if parallel && f.name == "main" {
			out.Call("", "void", enable)
		}
		count = 0
		for j, r := range records {
			if scalarPoll && r.ScalarFrameSetup() {
				continue
			}
			if scalarPoll && r.Kind == ir.TargetCall && r.Target == "tj_gc_poll" {
				continue
			}
			if (r.ScalarEnter() && parallel) || (scalarPoll && r.Kind == ir.TargetCall && r.Target == "tj_gc_enter") {
				out.Call("", "void", "tj_scalar_enter")
			} else if (r.ScalarLeave() && parallel) || (scalarPoll && r.Kind == ir.TargetCall && r.Target == "tj_gc_leave") {
				out.Call("", "void", "tj_scalar_leave")
			} else if r.Kind == ir.TargetCall {
				call(out, r)
			} else {
				if r.Kind == ir.TargetPhi {
					r.Args = append([]ir.TargetArg(nil), r.Args...)
					for i, a := range r.Args {
						if v := edges[a.Type]; v != "" {
							r.Args[i].Type = v
						}
					}
				}
				out.Records = append(out.Records, r)
			}
			if insert[j] {
				count++
				flag := fmt.Sprintf("%%tj.error.flag.%d", count)
				cont := fmt.Sprintf("tj.error.cont.%d", count)
				out.Call(flag, "i1", "tj_has_error")
				out.Cond(flag, "tj.error.propagate", cont)
				out.Label(cont)
			}
		}
		if count > 0 {
			out.Label("tj.error.propagate")
			if f.name == "main" {
				call(out, ir.TargetRecord{Kind: ir.TargetCall, Type: "void", Target: "tj_report_error"})
			}
			if cleanup == "gc" {
				out.Call("", "void", "tj_gc_leave", ir.TargetArg{Type: "ptr", Value: "%sir.gc.frame"})
			} else if cleanup == "scalar" && parallel {
				out.Call("", "void", "tj_scalar_leave")
			}
			v := "0"
			switch f.result {
			case "ptr":
				v = "null"
			case "double":
				v = "0.0"
			}
			if f.name == "main" {
				v = "1"
			}
			out.Ret(f.result, v)
		}
		if e := out.Verify(); e != nil {
			return "", fmt.Errorf("finalized retained %s: %w", f.name, e)
		}
		f.body = out
		// Validate final calls before packing. All callee signatures are already
		// registered, so no other function body needs to stay materialized.
		for _, r := range f.body.Records {
			if r.Kind != ir.TargetCall {
				continue
			}
			if i, ok := defs[r.Target]; ok {
				callee := m.functions[i]
				if r.Type != callee.result || len(r.Args) != len(callee.params) {
					return "", fmt.Errorf("retained call ABI mismatch %s -> %s", f.name, r.Target)
				}
				for i, a := range r.Args {
					if a.Type != callee.params[i].Type {
						return "", fmt.Errorf("retained call operand mismatch %s -> %s", f.name, r.Target)
					}
				}
			} else {
				sig, ok := decls[r.Target]
				if !ok || len(sig) != len(r.Args)+1 || sig[0] != r.Type {
					return "", fmt.Errorf("retained runtime ABI mismatch %s -> %s", f.name, r.Target)
				}
				for i, a := range r.Args {
					if a.Type != sig[i+1] {
						return "", fmt.Errorf("retained runtime operand mismatch %s -> %s", f.name, r.Target)
					}
				}
			}
		}
		if knob.CompilerCompactTarget.Get() != "0" {
			tape, err := ir.PackTargetBody(f.body)
			if err != nil {
				return "", fmt.Errorf("pack retained %s: %w", f.name, err)
			}
			f.tape = tape
			f.body = nil
		}
		f.borrow = nil
		f.boxes = nil
		final = append(final, f)
		// Drop the original body and borrow facts as soon as they are consumed.
		m.functions[fi].body = nil
		m.functions[fi].borrow = nil
		m.functions[fi].boxes = nil
	}

	// First and only complete LLVM formatting pass for this retained module.
	var w strings.Builder
	w.Grow(nrecords * 50)
	w.WriteString("; TJ native compiler output\nsource_filename = \"tj\"\n")
	for _, d := range declOrder {
		fmt.Fprintf(&w, "declare %s @%s(%s)\n", d[1], d[0], strings.Join(d[2:], ", "))
	}
	for fi, f := range final {
		w.WriteString("define ")
		if f.internal {
			w.WriteString("internal ")
		}
		fmt.Fprintf(&w, "%s @%s(", f.result, f.name)
		for i, p := range f.params {
			if i > 0 {
				w.WriteString(", ")
			}
			fmt.Fprintf(&w, "%s %s", p.Type, p.Value)
		}
		w.WriteString(") {\nentry:\n")
		if f.tape != nil {
			f.tape.Render(&w)
		} else {
			for _, r := range f.body.Records {
				r.Render(&w, nil)
			}
		}
		w.WriteString("}\n")
		final[fi].tape = nil
		final[fi].body = nil
	}
	if knob.CompilerFinalTrace.Get() == "1" {
		fmt.Fprintf(os.Stderr, "TJ stage0 retained module functions=%d instructions=%d calls=%d globals=0 text_imports=0 legacy_escape=0\n", len(m.functions), nrecords, ncalls)
	}
	return w.String(), nil
}
