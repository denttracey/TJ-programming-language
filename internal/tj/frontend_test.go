package tj

import "testing"

func TestTabIndentation(t *testing.T) {
	src := "fn main():\n\tprint(\"ok\")\n"
	ts, err := Lex(src)
	if err != nil {
		t.Fatal(err)
	}
	p, err := Parse(ts)
	if err != nil {
		t.Fatal(err)
	}
	if err = Check(p); err != nil {
		t.Fatal(err)
	}
}
func TestBraceLiteralLayout(t *testing.T) {
	inline := `struct Foo:
    n: int
    labels: map[string]string

fn main():
    let x = 42
    let empty = []string{}
    for item in []Foo{Foo{n: x, labels: {"answer": f"{x}",},},}:
        println(item.n)
    let mapping = {"still": "in scope"}
    if len(mapping) > 0:
        println(len(empty))
`
	multiline := `struct Foo:
    n: int
    labels: map[string]string

fn main():
    let x = 42
    let empty = []string{
        # Newlines and braces in comments are ignored: { }}
}
    for item in []Foo{
 Foo{
     n: x,
     labels: {
         "answer": f"{x}", # }

},
    },
            }: # Indent the suite relative to the "for" line.
        println(item.n)
    let mapping = {
      "still": "in scope"
    } # close at block indent
    if len(mapping) > 0:
        println(len(empty))
`
	want, err := Lex(inline)
	if err != nil {
		t.Fatal(err)
	}
	got, err := Lex(multiline)
	if err != nil {
		t.Fatal(err)
	}
	if len(got) != len(want) {
		t.Fatalf("multiline input emitted %d tokens, want %d", len(got), len(want))
	}
	for i, token := range got {
		if token.Kind != want[i].Kind || token.Text != want[i].Text {
			t.Fatalf("token %d = %+v, want %s %q", i, token, want[i].Kind, want[i].Text)
		}
	}
	program, err := Parse(got)
	if err != nil {
		t.Fatal(err)
	}
	if err := Check(program); err != nil {
		t.Fatal(err)
	}
}

func TestBraceLiteralDelimiterErrors(t *testing.T) {
	for _, tc := range []struct {
		source string
		want   string
	}{
		{"fn main():\n    let x = []int{1}}\n", "TJ:2:21: unmatched '}'"},
		{"fn main():\n    let x = []int{1}\n    let y = []int{\n 2,\n", "TJ:3:18: unclosed '{'"},
	} {
		_, err := Lex(tc.source)
		if err == nil || err.Error() != tc.want {
			t.Errorf("Lex(%q) error = %v, want %q", tc.source, err, tc.want)
		}
	}
}

func TestTypeErrorHasLocation(t *testing.T) {
	src := "fn main():\n    let n = \"text\"\n    if n:\n        print(n)\n"
	ts, err := Lex(src)
	if err != nil {
		t.Fatal(err)
	}
	p, err := Parse(ts)
	if err != nil {
		t.Fatal(err)
	}
	err = Check(p)
	if err == nil {
		t.Fatal("expected type error")
	}
	if got := err.Error(); got[:3] != "TJ:" {
		t.Fatalf("expected source location, got %q", got)
	}
}
func TestFunctionAndCollections(t *testing.T) {
	src := "fn twice(n: int) -> int:\n    return n * 2\nfn main():\n    let xs = [twice(2), twice(3)]\n    print(xs[0])\n"
	ts, err := Lex(src)
	if err != nil {
		t.Fatal(err)
	}
	p, err := Parse(ts)
	if err != nil {
		t.Fatal(err)
	}
	if err = Check(p); err != nil {
		t.Fatal(err)
	}
}

func TestBytecodeRoundTrip(t *testing.T) {
	src := "fn main():\n    print(\"bytecode\")\n"
	ts, err := Lex(src)
	if err != nil {
		t.Fatal(err)
	}
	program, err := Parse(ts)
	if err != nil {
		t.Fatal(err)
	}
	bc, err := Compile(program)
	if err != nil {
		t.Fatal(err)
	}
	data, err := MarshalBytecode(bc)
	if err != nil {
		t.Fatal(err)
	}
	loaded, err := UnmarshalBytecode(data)
	if err != nil {
		t.Fatal(err)
	}
	if len(loaded.Main) != len(bc.Main) {
		t.Fatalf("instruction count changed: %d != %d", len(loaded.Main), len(bc.Main))
	}
	if err := RunBytecode(loaded); err != nil {
		t.Fatal(err)
	}
}

func TestVMInstructionLevelControlFlowAndCollections(t *testing.T) {
	src := `fn main():
    var total = 0
    for i := 0; i < 8; i++:
        if i == 2:
            continue
        if i == 6:
            break
        total += i
    let values = [1, 2]
    values[0] = 9
    let ok = true || false
    let no = false && true
    print(total, values[0], ok, no)
`
	ts, err := Lex(src)
	if err != nil {
		t.Fatal(err)
	}
	p, err := Parse(ts)
	if err != nil {
		t.Fatal(err)
	}
	bc, err := Compile(p)
	if err != nil {
		t.Fatal(err)
	}
	if bc.Version != 2 || len(bc.Functions) == 0 {
		t.Fatalf("expected v2 function bytecode")
	}
	for _, in := range bc.Functions[0].Code {
		if in.Op == 0 {
			t.Fatal("invalid opcode")
		}
	}
	if err := RunBytecode(bc); err != nil {
		t.Fatal(err)
	}
}

func TestTJHeapMarkSweepAndCycles(t *testing.T) {
	m := NewTJMemory()
	cycle := m.NewMap(nil)
	child := m.NewArray([]TJValue{IntValue(7)})
	if err := m.SetIndex(cycle, m.StringValue("self"), cycle); err != nil {
		t.Fatal(err)
	}
	if err := m.SetIndex(cycle, m.StringValue("child"), child); err != nil {
		t.Fatal(err)
	}
	m.Collect([]TJValue{cycle})
	if got, _, _, _, _ := m.Stats(); got != 2 {
		t.Fatalf("rooted cycle should retain 2 objects, got %d", got)
	}
	m.Collect(nil)
	if got, _, _, reclaimed, _ := m.Stats(); got != 0 || reclaimed != 2 {
		t.Fatalf("unreachable cycle: objects=%d reclaimed=%d", got, reclaimed)
	}
}

func TestCompilerEmitsLexicalScopesAndLoopUnwinds(t *testing.T) {
	src := `fn main():
    for i := 0; i < 4; i++:
        if i == 1:
            continue
        if i == 3:
            break
        let local = [i]
        print(local[0])
`
	ts, err := Lex(src)
	if err != nil {
		t.Fatal(err)
	}
	program, err := Parse(ts)
	if err != nil {
		t.Fatal(err)
	}
	bc, err := Compile(program)
	if err != nil {
		t.Fatal(err)
	}
	entered, left, unwinding := 0, 0, false
	for _, in := range bc.Functions[0].Code {
		switch in.Op {
		case OpEnterScope:
			entered++
		case OpLeaveScope:
			left++
		case OpJump:
			if in.B > 0 {
				unwinding = true
			}
		}
	}
	if entered == 0 || left == 0 || !unwinding {
		t.Fatalf("expected lexical scope opcodes and unwind jumps; enter=%d leave=%d unwind=%v", entered, left, unwinding)
	}
	if err := RunBytecode(bc); err != nil {
		t.Fatal(err)
	}
}

func TestCheckerScopesStructsMapsAndLoopControl(t *testing.T) {
	valid := `struct Person:
    name: string
    age: int
fn twice(n: int) -> int:
    return n * 2
fn main():
    var p = Person{name: "Ada", age: 36}
    var scores: map[string]int = {"math": 90}
    var pending: int
    pending = 2
    scores["math"] += pending
    let values = [1, 2, 3]
    let empty = []
    let typedEmpty = []int{}
    var nested: map[string][]int = {"numbers": []int{1, 2}}
    push(values, 4)
    for i := 0; i < len(values); i++:
        if i == 2:
            continue
        p.age += values[i]
    while p.age < 50:
        p.age++
        if p.age == 48:
            break
    print(toUpper(p.name), twice(p.age), scores["math"])
`
	bad := []struct {
		name string
		src  string
	}{
		{"unknown struct field", `struct Person:
    age: int
fn main():
    let p = Person{age: 1, name: "Ada"}
`},
		{"map key mismatch", `fn main():
    let m: map[string]int = {"one": 1}
    let x = m[2]
`},
		{"map value mismatch", `fn main():
    var m: map[string]int = {"one": 1}
    m["one"] = "bad"
`},
		{"struct field assignment mismatch", `struct Person:
    age: int
fn main():
    var p = Person{age: 1}
    p.age = "bad"
`},
		{"break outside loop", `fn main():
    break
`},
		{"branch scope", `fn main():
    if true:
        let hidden = 1
    print(hidden)
`},
		{"for scope", `fn main():
    for i := 0; i < 1; i++:
        print(i)
    print(i)
`},
		{"continue outside loop", `fn main():
    continue
`},
	}
	check := func(src string) error {
		ts, err := Lex(src)
		if err != nil {
			return err
		}
		p, err := Parse(ts)
		if err != nil {
			return err
		}
		return Check(p)
	}
	if err := check(valid); err != nil {
		t.Fatalf("valid aggregate/scope/loop program rejected: %v", err)
	}
	for _, tc := range bad {
		t.Run(tc.name, func(t *testing.T) {
			if err := check(tc.src); err == nil {
				t.Fatal("expected checker rejection")
			}
		})
	}
	shadow := `fn main():
    let value = 1
    if true:
        let value = "shadow"
    print(value)
`
	if err := check(shadow); err != nil {
		t.Fatalf("nested lexical shadowing should be accepted: %v", err)
	}
}

func TestElifOnly(t *testing.T) {
	valid := "fn main():\n    if false:\n        println(0)\n    elif false:\n        println(1)\n    elif false:\n        println(2)\n    else:\n        if true:\n            println(\"else if\", `else if`) # else if\n"
	tokens, err := Lex(valid)
	if err != nil {
		t.Fatal(err)
	}
	program, err := Parse(tokens)
	if err != nil {
		t.Fatal(err)
	}
	if err = Check(program); err != nil {
		t.Fatal(err)
	}

	for _, tc := range []struct {
		source string
		want   string
	}{
		{"fn main():\n    if false:\n        println(0)\n    else if true:\n        println(1)\n", "TJ:4:1: 'else if' is unsupported; use 'elif'"},
		{"fn main():\n    if false:\n        println(0)\n    else   if true:\n        println(1)\n", "TJ:4:1: 'else if' is unsupported; use 'elif'"},
		{"fn main():\n    if false:\n        println(0)\n    else\tif true:\n        println(1)\n", "TJ:4:1: 'else if' is unsupported; use 'elif'"},
		{"fn main():\n    if true:\n        if false:\n            println(0)\n        else if true:\n            println(1)\n    else:\n        println(2)\n", "TJ:5:1: 'else if' is unsupported; use 'elif'"},
		{"fn main():\n    if false:\n        println(0)\n    elif false:\n        println(1)\n    else if true:\n        println(2)\n", "TJ:6:1: 'else if' is unsupported; use 'elif'"},
	} {
		tokens, err := Lex(tc.source)
		if err != nil {
			t.Fatal(err)
		}
		_, err = Parse(tokens)
		if err == nil || err.Error() != tc.want {
			t.Errorf("Parse(%q) = %v, want %q", tc.source, err, tc.want)
		}
	}
}
