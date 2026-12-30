package tj

import (
	"strings"
	"testing"
)

func TestRangeLoopTokens(t *testing.T) {
	cases := []struct {
		source string
		tokens string
	}{
		{"0..10", "NUMBER:0 ..:.. NUMBER:10"},
		{"0 .. 10", "NUMBER:0 ..:.. NUMBER:10"},
		{"1..n", "NUMBER:1 ..:.. IDENT:n"},
		{"1.0..2.0", "NUMBER:1.0 ..:.. NUMBER:2.0"},
		{"1e2..1e3", "NUMBER:1e2 ..:.. NUMBER:1e3"},
		{"0..1.5", "NUMBER:0 ..:.. NUMBER:1.5"},
		{"a.b..c.d", "IDENT:a .:. IDENT:b ..:.. IDENT:c .:. IDENT:d"},
		{"1..=5", "NUMBER:1 ..:.. =:= NUMBER:5"},
		{"0...5", "NUMBER:0 ..:.. .:. NUMBER:5"},
		{"..5", "..:.. NUMBER:5"},
		{"0..", "NUMBER:0 ..:.."},
		{"0..5..1", "NUMBER:0 ..:.. NUMBER:5 ..:.. NUMBER:1"},
		{"1.25e-3", "NUMBER:1.25e-3"},
	}
	for _, tc := range cases {
		t.Run(tc.source, func(t *testing.T) {
			tokens, err := Lex(tc.source)
			if err != nil {
				t.Fatal(err)
			}
			var parts []string
			for _, token := range tokens {
				if token.Kind != "NEWLINE" && token.Kind != "EOF" {
					parts = append(parts, token.Kind+":"+token.Text)
				}
			}
			if got := strings.Join(parts, " "); got != tc.tokens {
				t.Fatalf("tokens = %q, want %q", got, tc.tokens)
			}
		})
	}
}

func checkRangeSource(source string) error {
	tokens, err := Lex(source)
	if err != nil {
		return err
	}
	program, err := Parse(tokens)
	if err != nil {
		return err
	}
	return Check(program)
}

func TestRangeLoopTypesAndScope(t *testing.T) {
	valid := `fn count(a: int64, b: int64) -> int:
    let i = b
    var total = 0
    for i in a..i:
        total += i
    for i in 0..b:
        for i in 0..i:
            total += i
    return total + i
fn main():
    println(count(0, 5))
`
	if err := checkRangeSource(valid); err != nil {
		t.Fatal(err)
	}
	cases := []struct {
		body, want string
	}{
		{"for i in 1.0..2.0:\n        println(i)", "range start bound must be int or int64"},
		{"for i in 1e2..1e3:\n        println(i)", "range start bound must be int or int64"},
		{"for i in 0..1.5:\n        println(i)", "range end bound must be int or int64"},
		{"for i in \"a\"..2:\n        println(i)", "range start bound must be int or int64"},
		{"for i in 0..true:\n        println(i)", "range end bound must be int or int64"},
		{"let x: any = 3\n    for i in 0..x:\n        println(i)", "range end bound must be int or int64"},
		{"for i in []int{1}..2:\n        println(i)", "range start bound must be int or int64"},
		{"for i in 0..{1: 2}:\n        println(i)", "range end bound must be int or int64"},
		{"for i in 0..2:\n        i = 1", "cannot assign to immutable binding i"},
		{"for i in 0..2:\n        i += 1", "cannot assign to immutable binding i"},
		{"for i in 0..2:\n        println(i)\n    println(i)", "undefined variable 'i'"},
		{"for i in 0:\n        println(i)", "iteration requires a map or sequence"},
		{"for i in 1..=5:\n        println(i)", "expected expression"},
		{"for i in 0...5:\n        println(i)", "expected expression"},
		{"for i in ..5:\n        println(i)", rangeDelimiterError},
		{"for i in 0..:\n        println(i)", "expected expression"},
		{"for i in 0..5..1:\n        println(i)", rangeDelimiterError},
		{"for a, b in 0..5:\n        println(a)", "for-in loop requires one binding"},
		{"let r = 0..5", rangeDelimiterError},
		{"println(0..5)", rangeDelimiterError},
	}
	for _, tc := range cases {
		t.Run(tc.body, func(t *testing.T) {
			err := checkRangeSource("fn main():\n    " + tc.body + "\n")
			if err == nil || !strings.Contains(err.Error(), tc.want) || strings.Contains(err.Error(), "__tj_local_") {
				t.Fatalf("error = %v, want %q without internal identifiers", err, tc.want)
			}
		})
	}
}
