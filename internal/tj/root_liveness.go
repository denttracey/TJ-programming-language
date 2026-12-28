package tj

import (
	"fmt"
	"strconv"
	"strings"
)

// localRootLiveness performs backward fixed-point dataflow for nonescaping
// pointer allocas. Every SSA and aggregate root stays conservative. A local
// root can die only if all future paths overwrite it before reading it.
// The closed CFG parser rejects any unsupported control-flow instruction.
func localRootLiveness(allocas, body string) string {
	return localRootLivenessIndexed(allocas, body, newExactIRUseIndex(body))
}

func localRootLivenessIndexed(allocas, body string, indexUses irUseIndex) string {

	if !strings.Contains(allocas, " = alloca ptr\n") {
		return body
	}
	const gep = " = getelementptr ptr, ptr %tj.gc.roots, i64 "
	type block struct {
		name       string
		start, end int
		successors []int
		targets    []string
	}
	lines := strings.Split(body, "\n")
	blocks := []block{{name: "entry", start: 0, end: -1}}
	names := map[string]int{"entry": 0}
	for i, raw := range lines {
		s := strings.TrimSpace(raw)
		if s == "" || strings.HasPrefix(s, ";") {
			continue
		}
		if strings.HasSuffix(s, ":") {
			if blocks[len(blocks)-1].end < 0 {
				return body
			}
			name := strings.TrimSuffix(s, ":")
			if _, ok := names[name]; ok {
				return body
			}
			names[name] = len(blocks)
			blocks = append(blocks, block{name: name, start: i + 1, end: -1})
			continue
		}
		b := &blocks[len(blocks)-1]
		if b.end >= 0 {
			return body
		}
		if strings.HasPrefix(s, "br label %") {
			b.targets = []string{strings.TrimPrefix(s, "br label %")}
			b.end = i
		} else if strings.HasPrefix(s, "br i1 ") {
			p := strings.Split(s, ", label %")
			if len(p) != 3 {
				return body
			}
			b.targets = p[1:]
			b.end = i
		} else if strings.HasPrefix(s, "ret ") || s == "unreachable" {
			b.end = i
		} else if strings.Contains(s, " = phi ") || strings.Contains(s, "invoke ") || strings.Contains(s, "callbr ") || strings.HasPrefix(s, "switch ") || strings.HasPrefix(s, "indirectbr ") || strings.HasPrefix(s, "resume ") || strings.HasPrefix(s, "catchswitch ") || strings.HasPrefix(s, "catchret ") || strings.HasPrefix(s, "cleanupret ") {
			return body
		}
	}
	for i := range blocks {
		b := &blocks[i]
		if b.end < 0 {
			return body
		}
		for _, t := range b.targets {
			j, ok := names[t]
			if !ok {
				return body
			}
			b.successors = append(b.successors, j)
		}
	}
	// Index predecessors and direct local accesses once per function.
	pred := make([][]int, len(blocks))
	type access struct{ line, block int }
	accesses := map[string][]access{}
	for bi, b := range blocks {
		for _, succ := range b.successors {
			pred[succ] = append(pred[succ], bi)
		}
		for i := b.start; i <= b.end; i++ {
			s := strings.TrimSpace(lines[i])
			if !strings.HasPrefix(s, "store ptr ") && !strings.Contains(s, " = load ptr, ptr ") {
				continue
			}
			if at := strings.LastIndex(s, ", ptr "); at >= 0 {
				d := s[at+len(", ptr "):]
				accesses[d] = append(accesses[d], access{i, bi})
			}
		}
	}
	// Count all physical root slot definitions, so a local cannot clear a slot
	// shared with any other root. Validate every direct store's shadow update.
	physical := map[int]int{}
	for _, raw := range lines {
		s := strings.TrimSpace(raw)
		if a := strings.Index(s, gep); a >= 0 && strings.HasPrefix(s, "%tj.gc.r") {
			n, e := strconv.Atoi(s[a+len(gep):])
			if e != nil {
				return body
			}
			physical[n]++
		}
	}
	inserts := map[int]string{}
	// Epoch tags avoid clearing the complete scratch arrays for each local.
	kill, in, out, edgeClear := make([]int, len(blocks)), make([]int, len(blocks)), make([]int, len(blocks)), make([]int, len(blocks))
	epoch := 0
	work := make([]int, 0, len(blocks))
	killBlocks := make([]int, 0, len(blocks))
	outBlocks := make([]int, 0, len(blocks))
	for _, raw := range strings.Split(allocas, "\n") {
		s := strings.TrimSpace(raw)
		if !strings.HasSuffix(s, " = alloca ptr") {
			continue
		}
		local := strings.TrimSuffix(s, " = alloca ptr")
		uses, stores, slot := 0, 0, -1
		valid := true
		for _, a := range accesses[local] {
			i := a.line
			s := strings.TrimSpace(lines[i])
			if strings.HasSuffix(s, ", ptr "+local) {
				if strings.Contains(s, " = load ptr, ptr ") {
					uses++
				}
				if strings.HasPrefix(s, "store ptr ") {
					uses++
					stores++
					if i+2 >= len(lines) {
						valid = false
						continue
					}
					r := strings.TrimSpace(lines[i+1])
					a := strings.Index(r, gep)
					if a < 0 || !strings.HasPrefix(r, "%tj.gc.r") {
						valid = false
						continue
					}
					n, e := strconv.Atoi(r[a+len(gep):])
					value := strings.TrimSuffix(strings.TrimPrefix(s, "store ptr "), ", ptr "+local)
					if e != nil || n < 0 || strings.TrimSpace(lines[i+2]) != "store ptr "+value+", ptr "+r[:a] || (slot >= 0 && slot != n) {
						valid = false
						continue
					}
					slot = n
				}
			}
		}
		if !valid || slot < 0 || physical[slot] != stores || indexUses.exact[local] != uses {
			continue
		}
		epoch++
		work = work[:0]
		killBlocks = killBlocks[:0]
		outBlocks = outBlocks[:0]
		for _, a := range accesses[local] {
			s := strings.TrimSpace(lines[a.line])
			if strings.Contains(s, " = load ptr, ptr ") && kill[a.block] != epoch && in[a.block] != epoch {
				in[a.block] = epoch
				work = append(work, a.block)
			}
			if strings.HasPrefix(s, "store ptr ") && kill[a.block] != epoch {
				kill[a.block] = epoch
				killBlocks = append(killBlocks, a.block)
			}
		}
		for cursor := 0; cursor < len(work); cursor++ {
			for _, p := range pred[work[cursor]] {
				if out[p] != epoch {
					out[p] = epoch
					outBlocks = append(outBlocks, p)
				}
				if kill[p] != epoch && in[p] != epoch {
					in[p] = epoch
					work = append(work, p)
				}
			}
		}

		emit := func(at, bi int, where string) {
			name := fmt.Sprintf("%%tj.gc.dead.%d.%d.%s", slot, bi, where)
			inserts[at] += fmt.Sprintf("  %s%s%d\n  store ptr null, ptr %s\n", name, gep, slot, name)
		}
		// Only visit blocks touched by this local's stores or worklist.
		for _, bi := range outBlocks {
			for _, j := range blocks[bi].successors {
				if j != 0 && in[j] != epoch && edgeClear[j] != epoch {
					edgeClear[j] = epoch
					emit(blocks[j].start, j, "in")
				}
			}
		}
		for _, bi := range work {
			if len(blocks[bi].successors) > 0 && out[bi] != epoch {
				emit(blocks[bi].end, bi, "out")
			}
		}
		for _, bi := range killBlocks {
			if len(blocks[bi].successors) > 0 && out[bi] != epoch && in[bi] != epoch {
				emit(blocks[bi].end, bi, "out")
			}
		}

	}
	if len(inserts) == 0 {
		return body
	}
	var result strings.Builder
	for i, line := range lines {
		result.WriteString(inserts[i])
		result.WriteString(line)
		if i < len(lines)-1 {
			result.WriteByte('\n')
		}
	}
	return result.String()
}
