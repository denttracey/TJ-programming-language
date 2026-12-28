package tj

import (
	"strings"
	"testing"
)

// The index must retain the conservative legacy occurrence proofs, including
// textual prefix collisions, definitions, comments and adjacent identifiers.
func TestIRUseIndexMatchesLegacy(t *testing.T) {
	body := "%v1 = call ptr @tj_int(i64 1)\n%v10 = load ptr, ptr %v1\n" +
		"%v100 = call ptr @other(ptr %v10)\n%v1x = add i64 2, 3\n" +
		"store ptr %v1, ptr %arg.slot0\n; %v1%v11 %arg.slot01\n" +
		"%tj.gc.r1 = getelementptr ptr, ptr %tj.gc.roots, i64 0\n" +
		"%arg.slot0 %v3$ %v3_ %v3. %v3- %v3\n"
	index := newIRUseIndex(body)
	for _, name := range []string{"%v1", "%v10", "%v100", "%v11", "%v3", "%v30", "%v999"} {
		if got, want := index.prefix[name], strings.Count(body, name); got != want {
			t.Errorf("prefix %s: got %d want %d", name, got, want)
		}
	}
	for _, name := range []string{"%v1", "%v10", "%v100", "%v11", "%v3", "%v3$", "%v3_", "%v3.", "%v3-", "%arg.slot0", "%arg.slot01", "%tj.gc.roots", "%v999"} {
		if got, want := index.exact[name], rootTokenCount(body, name); got != want {
			t.Errorf("exact %s: got %d want %d", name, got, want)
		}
	}
}

func TestIRUseIndexIncrementalEdits(t *testing.T) {
	lines := []string{
		"  %v10 = call ptr @tj_int(i64 %v1)\n",
		"  %tj.gc.r0 = getelementptr ptr, ptr %tj.gc.roots, i64 0\n",
		"  store ptr %v10, ptr %tj.gc.r0\n",
		"  %v11 = call i64 @tj_unbox_int(ptr %v10)\n",
		"  %v1 = add i64 1, 2\n",
		"  ; %v1 %v10x %arg.slot0\n",
	}
	index := newIRUseIndex(strings.Join(lines, ""))
	edits := []struct {
		pos  int
		text string
	}{
		{0, ""}, {1, ""}, {2, ""},
		{3, "  %v11 = select i1 true, i64 %v1, i64 %v1\n"},
		{5, "  %v100 = load ptr, ptr %arg.slot0\n  ; %v1%v11\n"},
		{4, "  %v1 = add i64 %v100, 2\n"},
	}
	for _, edit := range edits {
		index.rewrite(lines, edit.pos, edit.text)
		fresh := newIRUseIndex(strings.Join(lines, ""))
		for _, pair := range [][2]map[string]int{{index.exact, fresh.exact}, {index.prefix, fresh.prefix}} {
			if len(pair[0]) != len(pair[1]) {
				t.Fatalf("index size differs after edit %v: %v vs %v", edit, pair[0], pair[1])
			}
			for k, v := range pair[1] {
				if pair[0][k] != v {
					t.Fatalf("index mismatch for %s after edit %v", k, edit)
				}
			}
		}
	}
}
