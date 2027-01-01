package ir

import (
	"math/bits"
	"sort"

	"tjlang/internal/tj/knob"
)

// rootCanClear proves no actual use of the SSA reference can follow the
// proposed clearing point. A cycle may terminate the search at reentry
// at a fresh managed SSA definition. Parameters and loop-carried
// values without a fresh definition still reject reentry.
func (f *Function) rootCanClear(v ValueID, block, after int) bool {
	seen := make([]bool, len(f.Blocks))
	queue := append([]int(nil), f.Blocks[block].End.Targets...)
	if !f.rootUnusedInBlock(v, block, after+1) {
		return false
	}
	for len(queue) > 0 {
		b := queue[0]
		queue = queue[1:]
		if b == block {
			if !f.localRootDefinition(v, block, after) {
				return false
			}
			continue
		}
		if seen[b] {
			continue
		}
		seen[b] = true
		if !f.rootUnusedInBlock(v, b, 0) {
			// Dominance independently prevents use before a fresh definition.
			// A different block can recreate the object on the next iteration.
			if f.localRootDefinition(v, b, len(f.Blocks[b].Instructions)-1) {
				continue
			}
			return false
		}
		queue = append(queue, f.Blocks[b].End.Targets...)
	}
	return true
}

func (f *Function) rootUnusedInBlock(v ValueID, b, start int) bool {
	bb := f.Blocks[b]
	if bb.End.Kind != "br" && bb.End.Value == v {
		return false
	}
	for _, in := range bb.Instructions[start:] {
		if in.Op == RootClear {
			continue
		}
		for _, a := range in.Args {
			if a == v {
				return false
			}
		}
	}
	return true
}

// The normal SSA dominance and root verifier independently reject any use
// before this definition. This additional local check is required before a
// reachability proof can stop at the next dynamic instance of a loop value.
func (f *Function) localRootDefinition(v ValueID, block, after int) bool {
	if v < ValueID(f.ParamCount()) {
		return false
	}
	rows := f.Blocks[block].Instructions
	for i := 1; i < len(rows) && i <= after; i++ {
		d, r := rows[i-1], rows[i]
		if d.ID == v && ManagedType(d.Type()) && r.Op == Root && len(r.Args) == 1 && r.Args[0] == v {
			return true
		}
	}
	return false
}

// rootUseIndex is an immutable index of the input graph for one root pass.
// Rewrites are built in a separate Function, so the indexed graph stays fixed.
type rootUseIndex struct {
	offsets              []int
	uses                 []ValueID
	defBlock, defRootPos []int
	fresh                []bool
}

func (f *Function) buildRootUseIndex() *rootUseIndex {
	x := &rootUseIndex{
		offsets:    make([]int, len(f.Blocks)+1),
		defBlock:   make([]int, f.Next),
		defRootPos: make([]int, f.Next),
		fresh:      make([]bool, f.Next),
	}
	for b, block := range f.Blocks {
		x.offsets[b] = len(x.uses)
		for i, in := range block.Instructions {
			if i+1 < len(block.Instructions) && ManagedType(in.Type()) {
				root := block.Instructions[i+1]
				if root.Op == Root && len(root.Args) == 1 && root.Args[0] == in.ID {
					x.defBlock[in.ID] = b + 1
					x.defRootPos[in.ID] = i + 1
					x.fresh[in.ID] = freshLoopRoot(in.Op)
				}
			}
			if in.Op != RootClear {
				x.uses = append(x.uses, in.Args...)
			}
		}
		x.offsets[b+1] = len(x.uses)
	}
	return x
}

// rootFutureUses indexes the same conservative reachability proof once per
// block. Cycles back to the clearing block reject every candidate. The
// independent verifier still checks each inserted clear using rootCanClear.
func (f *Function) rootFutureUses(block int, future []bool, seen []bool, queue []int) bool {
	return f.rootFutureUsesIndexed(f.buildRootUseIndex(), block, future, seen, queue)
}

func (f *Function) rootFutureUsesIndexed(index *rootUseIndex, block int, future []bool, seen []bool, queue []int) bool {
	clear(future)
	clear(seen)
	queue = append(queue[:0], block)
	seen[block] = true
	for head := 0; head < len(queue); head++ {
		b := queue[head]
		bb := f.Blocks[b]
		if bb.End.Kind != "br" && bb.End.Value >= 0 && bb.End.Value < f.Next {
			future[bb.End.Value] = true
		}
		if b != block {
			for _, v := range index.uses[index.offsets[b]:index.offsets[b+1]] {
				future[v] = true
			}
		}
		for _, t := range bb.End.Targets {
			if t == block {
				return false
			}
			if !seen[t] {
				seen[t] = true
				queue = append(queue, t)
			}
		}
	}
	return true
}

// Root-consuming operations cannot retain an untraced stack address: the
// verifier restricts managed operands to real boxed references, and stores
// publish to a traced heap or shadow slot. Keep operands through the call and
// its result-root poll; then shorten roots whose actual SSA uses are finished.
func rootTransfer(op Op) bool {
	switch op {
	case RuntimeCall, Unbox, Widen, RawPacked, StringBinary, DynamicEq, TaskSpawn, RaiseError, TypeCast, Root, Call, MethodCall, ClassInit, RootStore, FieldRead, FieldWrite, ScalarFieldWrite, ArrayRead, ArrayWrite, MapRead, MapWrite, ObjectNew, ScalarObjectNew, ClassNew, ArrayNew, MapNew:
		return true
	}
	return false
}

// A widened pointer is identical to its source. Only omit its root when
// the source has a unique root in the same block and remains rooted for
// every use of the alias. Cross-block uses and repeated roots fail closed.
func (f *Function) redundantWidenRoots(forwarded map[ValueID]ValueID) map[ValueID]ValueID {
	type rootSite struct{ block, pos, count, clearBlock, clearPos, clears int }
	sites := make([]rootSite, f.Next)
	widened := make([]bool, f.Next)
	for b, block := range f.Blocks {
		for i, in := range block.Instructions {
			switch in.Op {
			case Root:
				v := in.Args[0]
				sites[v].block, sites[v].pos = b, i
				sites[v].count++
			case RootClear:
				v := in.Args[0]
				sites[v].clearBlock, sites[v].clearPos = b+1, i
				sites[v].clears++
			case Widen:
				widened[in.ID] = true
			}
		}
	}
	candidates := map[ValueID]ValueID{}
	for b, block := range f.Blocks {
		for i, in := range block.Instructions {
			if in.Op != Widen || in.Type() != Any || len(in.Args) != 1 {
				continue
			}
			src := in.Args[0]
			site := sites[src]
			alias := sites[in.ID]
			if widened[src] || site.clears > 1 || site.count != 1 || site.block != b || site.pos >= i ||
				(site.clearBlock == b+1 && site.clearPos <= i) ||
				alias.count != 1 || alias.block != b {
				continue
			}
			if _, omitted := forwarded[src]; omitted {
				continue
			}
			if _, omitted := forwarded[in.ID]; omitted {
				continue
			}
			candidates[in.ID] = src
		}
	}
	for b, block := range f.Blocks {
		for i, in := range block.Instructions {
			for _, arg := range in.Args {
				src, ok := candidates[arg]
				if !ok {
					continue
				}
				site := sites[src]
				if b != site.block || (site.clearBlock == b+1 && i >= site.clearPos) {
					delete(candidates, arg)
				}
			}
		}
		if block.End.Kind != "br" {
			if src, ok := candidates[block.End.Value]; ok {
				site := sites[src]
				if b != site.block || site.clearBlock == b+1 {
					delete(candidates, block.End.Value)
				}
			}
		}
	}
	return candidates
}

// Default to freshly constructed loop-local values, not arbitrary borrowed
// references. The existing reentry/last-use proof still has to succeed.
func freshLoopRoot(op Op) bool {
	switch op {
	case Box, StringNew, ArrayNew, MapNew, ObjectNew, ScalarObjectNew:
		return true
	}
	return false
}

// ShortenRoots extends last-use proofs across calls and managed transfers.
func (f *Function) ShortenRoots() *Function {
	if f.Next > 768 || len(f.Blocks) > 64 || !f.HasManagedRoots() {
		return f
	}
	types := make([]Type, f.Next)
	alreadyCleared := make([]bool, f.Next)
	loopLocal := knob.CompilerLoopRootLifetime.Get()
	crossBlock := knob.CompilerCrossBlockLifetime.Get()
	paramRoots := 0
	for i, t := range f.Params() {
		types[ValueID(i)] = t
		if ManagedType(t) {
			paramRoots++
		}
	}
	for _, b := range f.Blocks {
		for _, in := range b.Instructions {
			types[in.ID] = in.Type()
			if in.Op == RootClear {
				alreadyCleared[in.Args[0]] = true
			}
		}
	}
	out := *f
	out.types = nil
	out.operands = wordSlab[ValueID]{}
	out.predecessors = wordSlab[int]{}
	out.Blocks = make([]Block, len(f.Blocks))
	changed := false
	last := make([]int, f.Next)
	future := make([]bool, f.Next)
	seenBlocks := make([]bool, len(f.Blocks))
	queue := make([]int, 0, len(f.Blocks))
	var index *rootUseIndex
	// A single-predecessor successor can clear a fresh root defined in its
	// branching predecessor when only the other arm uses that root.
	pred := make([]int, len(f.Blocks))
	if crossBlock != "0" {
		for b, block := range f.Blocks {
			for _, t := range block.End.Targets {
				if pred[t] == 0 {
					pred[t] = b + 1
				} else {
					pred[t] = -1
				}
			}
		}
	}
	for bi, b := range f.Blocks {
		out.Blocks[bi].End = b.End
		pending := map[int][]ValueID{}
		if p := pred[bi] - 1; p >= 0 && f.Blocks[p].End.Kind == "cond" &&
			(len(b.Instructions) == 0 || b.Instructions[0].Op != Phi) {
			other := f.Blocks[p].End.Targets[0]
			if other == bi {
				other = f.Blocks[p].End.Targets[1]
			}
			for i, in := range f.Blocks[p].Instructions {
				if !freshLoopRoot(in.Op) || !ManagedType(in.Type()) || alreadyCleared[in.ID] ||
					i+1 >= len(f.Blocks[p].Instructions) || f.Blocks[p].Instructions[i+1].Op != Root || f.Blocks[p].Instructions[i+1].Args[0] != in.ID {
					continue
				}
				if !f.rootUnusedInBlock(in.ID, other, 0) && f.rootCanClear(in.ID, bi, -1) {
					pending[-1] = append(pending[-1], in.ID)
				}
			}
		}
		clear(last)
		for ii, in := range b.Instructions {
			if in.Op != RootClear {
				for _, v := range in.Args {
					last[v] = ii + 1
				}
			}
		}
		proofReady, acyclic := false, false
		for ii, in := range b.Instructions {
			if !rootTransfer(in.Op) {
				continue
			}
			at := ii
			if ManagedType(in.Type()) {
				at++
			} // immediately following root
			// Preserve the complete parameter-root prologue. Unused incoming
			// references can die only after every managed parameter is rooted.
			if in.Op == Root && bi == 0 && ii < paramRoots {
				at = paramRoots - 1
			}
			if at >= len(b.Instructions) {
				continue
			}
			seen := map[ValueID]bool{}
			for _, a := range in.Args {
				if !ManagedType(types[a]) || alreadyCleared[a] || seen[a] || last[a] > at+1 {
					continue
				}
				seen[a] = true
				if !proofReady {
					if index == nil {
						index = f.buildRootUseIndex()
					}
					acyclic = f.rootFutureUsesIndexed(index, bi, future, seenBlocks, queue)
					proofReady = true
				}
				if (acyclic && !future[a]) || (!acyclic && loopLocal != "0" && index.defBlock[a] == bi+1 && index.defRootPos[a] <= at && (loopLocal == "1" || freshLoopRoot(b.Instructions[index.defRootPos[a]-1].Op)) && f.rootCanClear(a, bi, at)) || ((crossBlock == "1" && a >= ValueID(f.ParamCount()) || crossBlock != "0" && loopLocal != "0" && index.fresh[a] && index.defBlock[a] != bi+1) && f.rootCanClear(a, bi, at)) {
					pending[at] = append(pending[at], a)
				}
			}
		}
		if len(pending) == 0 {
			out.Blocks[bi] = b
			continue
		}
		for _, v := range pending[-1] {
			out.Emit(bi, Void, RootClear, "", v)
			changed = true
		}
		for ii, in := range b.Instructions {
			out.Blocks[bi].Instructions = append(out.Blocks[bi].Instructions, in)
			for _, v := range pending[ii] {
				out.Emit(bi, Void, RootClear, "", v)
				changed = true
			}
		}
	}
	if changed {
		if err := out.VerifyFast(); err == nil {
			return &out
		}
	}
	return f
}

// rootSlotLayout shares lifetimes ending in the same block or a contiguous
// single-entry unconditional chain. Other lifetimes stay dedicated.
func (f *Function) rootSlotLayout(roots int) ([]int, int) {
	if f.Next <= 768 && len(f.Blocks) > 1 && len(f.Blocks) <= 64 && roots >= 2 && roots <= 96 {
		if layout, count, ok := f.rootCFGLayout(roots); ok {
			return layout, count
		}
	}
	physical := make([]int, 0, roots)
	if roots == 0 {
		return physical, 0
	}
	type clearInfo struct{ count, block, pos int }
	clears := make([]clearInfo, f.Next)
	active := make([]int, f.Next)
	for bi, b := range f.Blocks {
		for ii, in := range b.Instructions {
			if in.Op == RootClear {
				v := in.Args[0]
				clears[v].count++
				clears[v].block = bi
				clears[v].pos = ii
			}
		}
	}
	// Only contiguous chains can be represented by the linear emission order.
	predCount := make([]int, len(f.Blocks))
	for _, b := range f.Blocks {
		for _, t := range b.End.Targets {
			predCount[t]++
		}
	}
	chain := func(from, to int) bool {
		if to <= from {
			return false
		}
		for b := from; b < to; b++ {
			end := f.Blocks[b].End
			if end.Kind != "br" || end.Targets[0] != b+1 || predCount[b+1] != 1 {
				return false
			}
		}
		return true
	}
	next := 0
	free := make([]int, 0)
	for bi, b := range f.Blocks {
		for ii, in := range b.Instructions {
			switch in.Op {
			case Root:
				v := in.Args[0]
				c := clears[v]
				balanced := c.count == 1 && ((c.block == bi && c.pos > ii) || chain(bi, c.block))
				slot := next
				if balanced && len(free) > 0 {
					slot = free[len(free)-1]
					free = free[:len(free)-1]
				} else {
					next++
				}
				physical = append(physical, slot)
				if balanced {
					active[v] = slot + 1
				}
			case RootSlot:
				physical = append(physical, next)
				next++
			case RootClear:
				v := in.Args[0]
				if active[v] > 0 {
					free = append(free, active[v]-1)
					active[v] = 0
				}
			}
		}
	}
	return physical, next
}

// Color only roots with explicit clears. A root is live from its store to
// its next clear along every CFG path, including backedges. A store OR clear
// of another root conflicts even if that other root was not yet live.
// Dedicated addressable slots and uncleared roots never share.
type rootMask [2]uint64

func (f *Function) rootCFGLayout(roots int) ([]int, int, bool) {
	type position struct {
		block, pos int
		value      ValueID
	}
	var candidates []position
	index := make([]int, f.Next)
	for i := range index {
		index[i] = -1
	}
	cleared := make([]bool, f.Next)
	for _, b := range f.Blocks {
		for _, in := range b.Instructions {
			if in.Op == RootClear {
				cleared[in.Args[0]] = true
			}
		}
	}
	for b, bb := range f.Blocks {
		for i, in := range bb.Instructions {
			if in.Op == Root && cleared[in.Args[0]] {
				v := in.Args[0]
				index[v] = len(candidates)
				candidates = append(candidates, position{b, i, v})
			}
		}
	}
	n := len(candidates)
	if n < 2 {
		return nil, 0, false
	}
	// Two words cover the bounded 96-root coloring domain.
	edges := make([]rootMask, n)
	for k, r := range candidates {
		seen := make([]bool, len(f.Blocks))
		queue := []int{}
		scan := func(b, start int) {
			for _, in := range f.Blocks[b].Instructions[start:] {
				if in.Op != Root && in.Op != RootClear {
					continue
				}
				v := in.Args[0]
				if v == r.value && in.Op == RootClear {
					return
				}
				j := index[v]
				if j >= 0 && j != k {
					edges[k][j/64] |= uint64(1) << (j % 64)
					edges[j][k/64] |= uint64(1) << (k % 64)
				}
			}
			queue = append(queue, f.Blocks[b].End.Targets...)
		}
		scan(r.block, r.pos+1)
		for q := 0; q < len(queue); q++ {
			b := queue[q]
			if seen[b] {
				continue
			}
			seen[b] = true
			scan(b, 0)
		}
	}
	var masks []rootMask
	physical := make([]int, 0, roots)
	for _, b := range f.Blocks {
		for _, in := range b.Instructions {
			if in.Op != Root && in.Op != RootSlot {
				continue
			}
			slot := len(masks)
			k := -1
			if in.Op == Root {
				k = index[in.Args[0]]
			}
			if k >= 0 {
				for i, m := range masks {
					if (m[0] != 0 || m[1] != 0) && m[0]&edges[k][0] == 0 && m[1]&edges[k][1] == 0 {
						slot = i
						break
					}
				}
			}
			if slot == len(masks) {
				masks = append(masks, rootMask{})
			}
			if k >= 0 {
				masks[slot][k/64] |= uint64(1) << (k % 64)
			}
			physical = append(physical, slot)
		}
	}
	// Try degree-first coloring. Keep the original layout unless this
	// strictly reduces physical slots; the independent verifier still checks it.
	colors, colorCount := colorRootsByDegree(edges)
	if colorCount+roots-n >= len(masks) {
		return physical, len(masks), true
	}
	physical = physical[:0]
	next := 0
	remap := make(map[int]int, colorCount)
	for _, b := range f.Blocks {
		for _, in := range b.Instructions {
			if in.Op != Root && in.Op != RootSlot {
				continue
			}
			if in.Op == Root && index[in.Args[0]] >= 0 {
				color := colors[index[in.Args[0]]]
				slot, ok := remap[color]
				if !ok {
					slot = next
					next++
					remap[color] = slot
				}
				physical = append(physical, slot)
			} else {
				physical = append(physical, next)
				next++
			}
		}
	}
	return physical, next, true
}

// Stable largest-degree-first coloring of the same interference graph.
// Dedicated slots are allocated separately, never included in the graph.
func colorRootsByDegree(edges []rootMask) ([]int, int) {
	order := make([]int, len(edges))
	for i := range order {
		order[i] = i
	}
	degree := func(i int) int { return bits.OnesCount64(edges[i][0]) + bits.OnesCount64(edges[i][1]) }
	sort.SliceStable(order, func(i, j int) bool { return degree(order[i]) > degree(order[j]) })
	colors := make([]int, len(edges))
	var masks []rootMask
	for _, k := range order {
		color := len(masks)
		for i, m := range masks {
			if m[0]&edges[k][0] == 0 && m[1]&edges[k][1] == 0 {
				color = i
				break
			}
		}
		if color == len(masks) {
			masks = append(masks, rootMask{})
		}
		masks[color][k/64] |= uint64(1) << (k % 64)
		colors[k] = color
	}
	return colors, len(masks)
}

// verifyPhysicalRootLayout checks the actual slot assignment rather than the
// interference graph. A root's store or clear must not overwrite another
// live reference on any reachable path. Addressable slots are never shared.
// Called only after Verify has established SSA and root-clear validity.
func (f *Function) verifyPhysicalRootLayout(layout []int, count int) bool {
	if count < 0 || count > len(layout) {
		return false
	}
	type site struct {
		b, i        int
		v           ValueID
		addressable bool
		slot        int
	}
	sites := make([]site, 0, len(layout))
	slotFor := make(map[ValueID]int)
	users := make([]int, count)
	for b, block := range f.Blocks {
		for i, in := range block.Instructions {
			if in.Op != Root && in.Op != RootSlot {
				continue
			}
			if len(sites) >= len(layout) {
				return false
			}
			slot := layout[len(sites)]
			if slot < 0 || slot >= count {
				return false
			}
			v := in.ID
			if in.Op == Root {
				if len(in.Args) != 1 {
					return false
				}
				v = in.Args[0]
			}
			if v < 0 || v >= f.Next {
				return false
			}
			if _, exists := slotFor[v]; exists {
				return false // ambiguous multiple root sites must never be compacted
			}
			slotFor[v] = slot
			users[slot]++
			sites = append(sites, site{b, i, v, in.Op == RootSlot, slot})
		}
	}
	if len(sites) != len(layout) {
		return false
	}
	for _, n := range users {
		if n == 0 {
			return false
		}
	}
	for _, s := range sites {
		if users[s.slot] == 1 {
			continue
		}
		if s.addressable {
			return false
		}
		// Do not permit expensive verification to become an unbounded compiler job.
		if len(sites) > 96 || f.Next > 768 || len(f.Blocks) > 64 {
			return false
		}
		type point struct{ b, i int }
		queue := []point{{s.b, s.i + 1}}
		seen := map[point]bool{}
		for len(queue) > 0 {
			p := queue[0]
			queue = queue[1:]
			if seen[p] {
				continue
			}
			seen[p] = true
			block := f.Blocks[p.b]
			live := true
			for _, in := range block.Instructions[p.i:] {
				if in.Op != Root && in.Op != RootClear {
					continue
				}
				if len(in.Args) != 1 {
					return false
				}
				v := in.Args[0]
				if v < 0 || v >= f.Next {
					return false
				}
				if in.Op == RootClear && v == s.v {
					live = false
					break
				}
				if slot, exists := slotFor[v]; exists && slot == s.slot && v != s.v {
					return false
				}
			}
			if live {
				for _, b := range block.End.Targets {
					if b < 0 || b >= len(f.Blocks) {
						return false
					}
					queue = append(queue, point{b, 0})
				}
			}
		}
	}
	return true
}

func (f *Function) checkedRootSlotLayout(roots int) ([]int, int) {
	layout, count := f.rootSlotLayout(roots)
	identity := count == roots && len(layout) == roots
	for i, slot := range layout {
		identity = identity && slot == i
	}
	if identity || f.verifyPhysicalRootLayout(layout, count) {
		return layout, count
	}
	// Safe, deterministic fallback; no unverified sharing reaches the emitter.
	layout = make([]int, roots)
	for i := range layout {
		layout[i] = i
	}
	return layout, roots
}
