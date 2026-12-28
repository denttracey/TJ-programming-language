package ir

import (
	"fmt"
	"os"
	"strconv"
	"strings"
	"testing"
)

// Frozen previous formatting grammar used only as a differential oracle.
var priorTargetFormats = [...]string{
	"  %s = alloca [%d x i8]\n",
	"  store [%d x i8] c\"%s\\00\", ptr %s\n",
	"  ; TJ structured body\n",
	"  ; TJ scalar region enter\n",
	"  %%sir.gc.frame = alloca [3 x ptr]\n",
	"  %%sir.gc.roots = alloca [%d x ptr]\n",
	"  store [%d x ptr] zeroinitializer, ptr %%sir.gc.roots\n",
	"  %s = alloca %s\n",
	"  %%sir.pack.%d = alloca [%d x ptr]\n",
	"  %s = alloca [%d x %s]\n",
	"  %s = getelementptr inbounds [%d x %s], ptr %s, i64 0, i64 %d\n",
	"  store %s %s, ptr %s\n",
	"  %s.ok = icmp ult i64 %s, %d\n",
	"  %s.idx = select i1 %s.ok, i64 %s, i64 %d\n",
	"  %s.ptr = getelementptr inbounds [%d x %s], ptr %s, i64 0, i64 %s.idx\n",
	"  %s = load %s, ptr %s.ptr\n",
	"  %s.val = select i1 %s.ok, %s %s, %s zeroinitializer\n",
	"  store %s %s.val, ptr %s.ptr\n",
	"  store ptr null, ptr %%sir.root.%d\n",
	"  %s = getelementptr ptr, ptr %%sir.gc.roots, i64 %d\n",
	"  %s = load ptr, ptr %s\n",
	"  store ptr %s, ptr %s\n",
	"  %s = load %s, ptr %s\n",
	"  %%sir.root.%d = getelementptr ptr, ptr %%sir.gc.roots, i64 %d\n",
	"  store ptr %s, ptr %%sir.root.%d\n",
	"  %%sir.bool.%d = zext i1 %s to i32\n",
	"  %%sir.pack.%d.%d = getelementptr inbounds [%d x ptr], ptr %s, i32 0, i32 %d\n",
	"  store ptr %s, ptr %%sir.pack.%d.%d\n",
	"  %s = select i1 true, ptr %s, ptr null\n",
	"  %s = getelementptr inbounds [%d x ptr], ptr %s, i32 0, i32 %d\n",
	"  ; TJ static identical private edge\n",
	"  ; TJ static identical private array edge\n",
	"  %s = sitofp i64 %s to double\n",
	"  %s = fneg double %s\n",
	"  %s = sub i64 0, %s\n",
	"  %s = xor i1 %s, true\n",
	"  %s = s%s i64 %s, %s\n",
	"  %s = %s %s %s, %s\n",
	"  ; TJ scalar region leave\n",
	"  ret %s %s\n",
	"  br label %%%s\n",
	"  br i1 %s, label %%sir.b%d, label %%sir.b%d\n",
	"  br i1 %s, label %%%s, label %%%s\n",
	"  %s = alloca [64 x i8], align 16\n",
}

func TestCanonicalAllConstructionShapes(t *testing.T) {
	for k, pattern := range priorTargetFormats {
		var fields []any
		for i := 0; i < len(pattern); i++ {
			if pattern[i] != '%' {
				continue
			}
			i++
			if pattern[i] == '%' {
				continue
			}
			if pattern[i] == 'd' {
				fields = append(fields, ValueID(len(fields)+2))
			} else if pattern[i] == 's' {
				fields = append(fields, fmt.Sprintf("v%d", len(fields)))
			}
		}
		if k == 16 {
			fields[4] = fields[2]
		}
		// Previous record 1 retained pre-escaped content; current stores raw bytes.
		var oldFields []any
		oldFields = append(oldFields, fields...)
		if k == 1 {
			fields[1] = "line\n\"é"
			oldFields[1] = `line\0A\22\C3\A9`
		}
		r := priorConstructionRecord{Kind: k, Fields: fields}
		var w strings.Builder
		r.canonical().render(&w, nil)
		if want := fmt.Sprintf(pattern, oldFields...); w.String() != want {
			t.Fatalf("kind %d\ngot %q\nwant %q", k, w.String(), want)
		}
	}
}
func TestNativeCanonicalTargetShapeParity(t *testing.T) {
	src, err := os.ReadFile("../../../selfhost/ir/model.tj")
	if err != nil {
		t.Fatal(err)
	}
	const prefix = "let widths=["
	_, rest, ok := strings.Cut(string(src), prefix)
	if !ok {
		t.Fatal("native target width table missing")
	}
	body, _, ok := strings.Cut(rest, "]")
	if !ok {
		t.Fatal("native width table malformed")
	}
	widths := []int{0, 1, 1, 2, 3, 3, 0, 5, 5, 5, 4, 0, 0, 1, 3, 2, 3, 1}
	items := strings.Split(body, ",")
	if len(items) != len(widths) || canonicalStackBox != len(widths)-1 {
		t.Fatal("canonical target kind count mismatch")
	}
	for i, item := range items {
		n, e := strconv.Atoi(strings.TrimSpace(item))
		if e != nil || n != widths[i] {
			t.Fatalf("native canonical kind %d width mismatch", i)
		}
	}
}
