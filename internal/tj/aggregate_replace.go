package tj

import (
	"fmt"
	"strconv"
	"strings"
)

// rootMirror checks the generated root pair rather than relying on an
// assumed instruction count. Only original compiler-produced IR is accepted.
func rootMirror(gep, store, value string) bool {
	s := strings.TrimSpace(gep)
	at := strings.Index(s, " = getelementptr ptr, ptr %tj.gc.roots, i64 ")
	return at >= 0 && strings.HasPrefix(s, "%tj.gc.r") && strings.TrimSpace(store) == "store ptr "+value+", ptr "+s[:at]
}

func smallArrayNumber(s string) (int, bool) {
	if len(s) == 0 || len(s) > 2 {
		return 0, false
	}
	for _, c := range s {
		if c < '0' || c > '9' {
			return 0, false
		}
	}
	n, err := strconv.Atoi(s)
	return n, err == nil && n <= 32 && strconv.Itoa(n) == s
}

// Follow up to eight straight-line, single-assignment private local copies.
// All pointer uses are counted before rewriting anything. Each copy either
// leads to an audited read or a final private slot with multiple audited reads.
func freshArrayAliases(allocas string, indexUses irUseIndex, lines []string, start int, value string) (string, int, []int, bool) {
	var erase []int
	pos := start
	for step := 0; step < 8; step++ {
		if pos >= len(lines) {
			return "", 0, nil, false
		}
		store := strings.TrimSpace(lines[pos])
		prefix := "store ptr " + value + ", ptr "
		if !strings.HasPrefix(store, prefix) {
			break
		}
		slot := strings.TrimPrefix(store, prefix)
		if pos+2 >= len(lines) || !strings.HasPrefix(slot, "%v") || !strings.Contains("\n"+allocas, "\n  "+slot+" = alloca ptr\n") || indexUses.exact[value] != 4 || !rootMirror(lines[pos+1], lines[pos+2], value) {
			return "", 0, nil, false
		}
		if indexUses.exact[slot] > 2 {
			return value, pos, erase, true
		}
		if indexUses.exact[slot] != 2 {
			return "", 0, nil, false
		}
		erase = append(erase, pos, pos+1, pos+2)
		pos += 3
		// The self-hosted compiler may materialize a dead null initializer. No
		// calls other than these null constructors and polls may intervene.
		for skipped := 0; skipped < 2 && pos+3 < len(lines); skipped++ {
			d := strings.TrimSpace(lines[pos])
			suffix := " = call ptr @tj_null()"
			if !strings.HasPrefix(d, "%v") || !strings.HasSuffix(d, suffix) {
				break
			}
			name := strings.TrimSuffix(d, suffix)
			if indexUses.exact[name] != 2 || !rootMirror(lines[pos+1], lines[pos+2], name) || strings.TrimSpace(lines[pos+3]) != "call void @tj_gc_poll()" {
				return "", 0, nil, false
			}
			pos += 4
		}
		if pos+2 >= len(lines) {
			return "", 0, nil, false
		}
		load := strings.TrimSpace(lines[pos])
		suffix := " = load ptr, ptr " + slot
		if !strings.HasPrefix(load, "%v") || !strings.HasSuffix(load, suffix) {
			return "", 0, nil, false
		}
		next := strings.TrimSuffix(load, suffix)
		if !rootMirror(lines[pos+1], lines[pos+2], next) {
			return "", 0, nil, false
		}
		erase = append(erase, pos, pos+1, pos+2)
		pos += 3
		value = next
	}
	return value, pos, erase, indexUses.exact[value] == 3
}

// replaceRepeatedArrayReads accepts a single private slot and a contiguous
// sequence of constant reads and restricted integer writes in the allocation block. Every use of the slot,
// loaded array, and key must be accounted for before any instruction changes.
// Element backing-buffer roots remain intact across all retained polls.
func replaceRepeatedArrayReads(allocas string, uses irUseIndex, lines []string, allocation, start, n int, arr, base string, aliases []int) bool {
	if start+2 >= len(lines) || uses.exact[arr] != 4 {
		return false
	}
	prefix := "store ptr " + arr + ", ptr "
	store := strings.TrimSpace(lines[start])
	if !strings.HasPrefix(store, prefix) {
		return false
	}
	slot := strings.TrimPrefix(store, prefix)
	if !strings.HasPrefix(slot, "%v") || !strings.Contains("\n"+allocas, "\n  "+slot+" = alloca ptr\n") || !rootMirror(lines[start+1], lines[start+2], arr) {
		return false
	}
	count := uses.exact[slot] - 1
	if count < 2 || count > 32 {
		return false
	}
	erase := append(aliases, allocation, allocation+1, allocation+2, start, start+1, start+2)
	edits := map[int]string{}
	pos := start + 3
	for j := 0; j < count; j++ {
		for skipped := 0; skipped < 2 && pos+3 < len(lines); skipped++ {
			d := strings.TrimSpace(lines[pos])
			suffix := " = call ptr @tj_null()"
			if !strings.HasPrefix(d, "%v") || !strings.HasSuffix(d, suffix) {
				break
			}
			name := strings.TrimSuffix(d, suffix)
			if uses.exact[name] != 2 || !rootMirror(lines[pos+1], lines[pos+2], name) || strings.TrimSpace(lines[pos+3]) != "call void @tj_gc_poll()" {
				return false
			}
			pos += 4
		}
		if pos+8 >= len(lines) {
			return false
		}
		load := strings.TrimSpace(lines[pos])
		suffix := " = load ptr, ptr " + slot
		if !strings.HasPrefix(load, "%v") || !strings.HasSuffix(load, suffix) {
			return false
		}
		alias := strings.TrimSuffix(load, suffix)
		if uses.exact[alias] != 3 || !rootMirror(lines[pos+1], lines[pos+2], alias) {
			return false
		}
		kp := pos + 3
		kd := strings.TrimSpace(lines[kp])
		const keyPrefix = " = call ptr @tj_int(i64 "
		k := strings.Index(kd, keyPrefix)
		if k < 3 || !strings.HasPrefix(kd, "%v") || !strings.HasSuffix(kd, ")") {
			return false
		}
		key := kd[:k]
		index, ok := smallArrayNumber(kd[k+len(keyPrefix) : len(kd)-1])
		if !ok || index >= n || uses.exact[key] != 3 || !rootMirror(lines[kp+1], lines[kp+2], key) || strings.TrimSpace(lines[kp+3]) != "call void @tj_gc_poll()" {
			return false
		}
		cp := kp + 4
		// Preserve bounded scalar computation and independently rooted write value.
		rhs := cp
		for cp < len(lines) && cp-rhs < 16 && arrayMutationScalarLine(lines[cp]) {
			cp++
		}
		writeValue := ""
		if cp+4 < len(lines) {
			d := strings.TrimSpace(lines[cp])
			if at := strings.Index(d, keyPrefix); at >= 3 && strings.HasPrefix(d, "%v") && strings.HasSuffix(d, ")") {
				candidate := d[:at]
				literal := d[at+len(keyPrefix) : len(d)-1]
				if arrayMutationInteger(literal) && uses.exact[candidate] == 3 && rootMirror(lines[cp+1], lines[cp+2], candidate) && strings.TrimSpace(lines[cp+3]) == "call void @tj_gc_poll()" {
					writeValue = candidate
					cp += 4
				}
			}
		}
		if writeValue == "" && cp != rhs {
			return false
		}
		if cp >= len(lines) {
			return false
		}
		use := strings.TrimSpace(lines[cp])
		u := strings.Index(use, " = ")
		if u < 3 || !strings.HasPrefix(use, "%v") {
			return false
		}
		result, call := use[:u], use[u+3:]
		tail := "(ptr " + alias + ", ptr " + key + ")"
		gep := "%tj.sroa." + result[1:]
		value := "%tj.sroa.value." + result[1:]
		replacement := fmt.Sprintf("  %s = getelementptr ptr, ptr %s, i64 %d\n", gep, base, index)
		next := cp + 1
		if writeValue != "" {
			if call != "call ptr @tj_setindex(ptr "+alias+", ptr "+key+", ptr "+writeValue+")" || cp+2 >= len(lines) || !rootMirror(lines[cp+1], lines[cp+2], result) {
				return false
			}
			replacement += "  store ptr " + writeValue + ", ptr " + gep + "\n  " + result + " = call ptr @tj_null()\n"
			next += 2
		} else if call == "call ptr @tj_index"+tail {
			if cp+2 >= len(lines) || !rootMirror(lines[cp+1], lines[cp+2], result) {
				return false
			}
			replacement += "  " + result + " = load ptr, ptr " + gep + "\n"
			next += 2
		} else {
			matched := false
			for _, spec := range []struct{ kind, typ string }{{"int", "i64"}, {"float", "double"}, {"bool", "i1"}} {
				if call == "call "+spec.typ+" @tj_index_"+spec.kind+tail {
					replacement += "  " + value + " = load ptr, ptr " + gep + "\n  " + result + " = call " + spec.typ + " @tj_unbox_" + spec.kind + "(ptr " + value + ")\n"
					matched = true
					break
				}
			}
			if !matched {
				return false
			}
		}
		if next >= len(lines) || strings.TrimSpace(lines[next]) != "call void @tj_gc_poll()" {
			return false
		}
		erase = append(erase, pos, pos+1, pos+2, kp, kp+1, kp+2)
		edits[cp] = replacement
		pos = next + 1
	}
	for _, p := range erase {
		uses.rewrite(lines, p, "")
	}
	for p, v := range edits {
		uses.rewrite(lines, p, v)
	}
	return true
}

// replaceFreshArrayRead removes a fresh array (including private copy chains) and its constant
// lookup key. Require a private entry buffer, a rooted store of every element,
// exactly one non-root use of both objects, and no intervening arbitrary call.
// The selected element still has its original store/SSA roots; retain every
// poll, and the consumer's original result root. No heap layout is assumed.
func replaceFreshArrayRead(allocas, body string) string {
	return replaceFreshArrayReadIndexed(allocas, body, newExactIRUseIndex(body))
}

func replaceFreshArrayReadIndexed(allocas, body string, indexUses irUseIndex) string {
	lines := strings.SplitAfter(body, "\n")
	const arrPrefix = " = call ptr @tj_array_fixed(i32 "
	const keyPrefix = " = call ptr @tj_int(i64 "
	for i := 1; i+8 < len(lines); i++ {
		def := strings.TrimSpace(lines[i])
		at := strings.Index(def, arrPrefix)
		if at < 3 || !strings.HasPrefix(def, "%v") || !strings.HasSuffix(def, ")") {
			continue
		}
		arr := def[:at]
		args := strings.Split(strings.TrimSuffix(def[at+len(arrPrefix):], ")"), ", ptr ")
		if len(args) != 2 {
			continue
		}
		n, ok := smallArrayNumber(args[0])
		if !ok || n == 0 {
			continue
		}
		base := args[1]
		arrayType := "[" + args[0] + " x ptr]"
		bp := base + " = getelementptr inbounds " + arrayType + ", ptr "
		prev := strings.TrimSpace(lines[i-1])
		suffix := ", i32 0, i32 0"
		if !strings.HasPrefix(base, "%v") || !strings.HasPrefix(prev, bp) || !strings.HasSuffix(prev, suffix) {
			continue
		}
		buf := prev[len(bp) : len(prev)-len(suffix)]
		if !strings.HasPrefix(buf, "%v") || !strings.Contains("\n"+allocas, "\n  "+buf+" = alloca "+arrayType+"\n") || indexUses.exact[buf] != n+1 || indexUses.exact[base] != 2 {
			continue
		}
		// Every original backing-buffer element store is followed by its own root.
		first := i - 1 - 4*n
		if first < 0 {
			continue
		}
		valid := true
		for j := 0; j < n; j++ {
			pos := first + j*4
			gep := strings.TrimSpace(lines[pos])
			sep := strings.Index(gep, " = ")
			if sep < 0 || !strings.HasPrefix(gep, "%v") || indexUses.exact[gep[:sep]] != 2 || gep[sep+3:] != fmt.Sprintf("getelementptr inbounds %s, ptr %s, i32 0, i32 %d", arrayType, buf, j) {
				valid = false
				break
			}
			store := strings.TrimSpace(lines[pos+1])
			dest := ", ptr " + gep[:sep]
			if !strings.HasPrefix(store, "store ptr ") || !strings.HasSuffix(store, dest) {
				valid = false
				break
			}
			value := store[len("store ptr ") : len(store)-len(dest)]
			if !rootMirror(lines[pos+2], lines[pos+3], value) {
				valid = false
				break
			}
		}
		if !valid || !rootMirror(lines[i+1], lines[i+2], arr) || strings.TrimSpace(lines[i+3]) != "call void @tj_gc_poll()" {
			continue
		}
		current, keyPos, erase, ok := freshArrayAliases(allocas, indexUses, lines, i+4, arr)
		if ok && indexUses.exact[current] == 4 && replaceRepeatedArrayReads(allocas, indexUses, lines, i, keyPos, n, current, base, erase) {
			continue
		}
		if !ok || indexUses.exact[current] != 3 || keyPos+4 >= len(lines) {
			continue
		}
		kd := strings.TrimSpace(lines[keyPos])
		k := strings.Index(kd, keyPrefix)
		if k < 3 || !strings.HasPrefix(kd, "%v") || !strings.HasSuffix(kd, ")") {
			continue
		}
		key := kd[:k]
		index, ok := smallArrayNumber(kd[k+len(keyPrefix) : len(kd)-1])
		if !ok || index >= n {
			continue
		}
		if !rootMirror(lines[keyPos+1], lines[keyPos+2], key) || strings.TrimSpace(lines[keyPos+3]) != "call void @tj_gc_poll()" {
			continue
		}
		use := strings.TrimSpace(lines[keyPos+4])
		u := strings.Index(use, " = ")
		if u < 3 || !strings.HasPrefix(use, "%v") {
			continue
		}
		result := use[:u]
		call := use[u+3:]
		tail := "(ptr " + current + ", ptr " + key + ")"
		gep := "%tj.sroa." + result[1:]
		value := "%tj.sroa.value." + result[1:]
		replacement := fmt.Sprintf("  %s = getelementptr ptr, ptr %s, i64 %d\n", gep, base, index)
		if call == "call ptr @tj_index"+tail {
			if keyPos+6 >= len(lines) || !rootMirror(lines[keyPos+5], lines[keyPos+6], result) {
				continue
			}
			replacement += "  " + result + " = load ptr, ptr " + gep + "\n"
		} else {
			match := false
			for _, spec := range []struct{ kind, typ string }{{"int", "i64"}, {"float", "double"}, {"bool", "i1"}} {
				if call == "call "+spec.typ+" @tj_index_"+spec.kind+tail {
					replacement += "  " + value + " = load ptr, ptr " + gep + "\n  " + result + " = call " + spec.typ + " @tj_unbox_" + spec.kind + "(ptr " + value + ")\n"
					match = true
					break
				}
			}
			if !match {
				continue
			}
		}
		if indexUses.exact[key] != 3 {
			continue
		}
		for _, p := range append(erase, i, i+1, i+2, keyPos, keyPos+1, keyPos+2) {
			indexUses.rewrite(lines, p, "")
		}
		indexUses.rewrite(lines, keyPos+4, replacement)
	}
	return strings.Join(lines, "")
}

func arrayMutationInteger(s string) bool {
	if _, err := strconv.ParseInt(s, 10, 64); err == nil {
		return true
	}
	if !strings.HasPrefix(s, "%v") || len(s) < 3 {
		return false
	}
	for _, c := range s[2:] {
		if c < '0' || c > '9' {
			return false
		}
	}
	return true
}
func arrayMutationScalarLine(line string) bool {
	d := strings.TrimSpace(line)
	at := strings.Index(d, " = ")
	if at < 3 || !strings.HasPrefix(d, "%v") {
		return false
	}
	op := d[at+3:]
	if strings.HasPrefix(op, "load i64, ptr ") {
		return true
	}
	for _, prefix := range []string{"add i64 ", "sub i64 ", "mul i64 ", "and i64 ", "or i64 ", "xor i64 "} {
		if strings.HasPrefix(op, prefix) {
			return true
		}
	}
	return false
}
