package qualification

import (
	"testing"
	"tjlang/internal/tj"
)

// These are semantic requirements, not snapshots of diagnostic wording.
func TestCheckerLanguageSemantics(t *testing.T) {
	cases := []struct {
		name, source string
		valid        bool
	}{
		{"immutable", "fn main():\n    let x = 1\n    x = 2\n", false},
		{"immutableCompound", "fn main():\n    let x = 1\n    x += 2\n", false},
		{"immutableParameter", "fn f(x: int):\n    x = 2\n", false},
		{"topLevelImmutable", "let x = 1\nx = 2\n", false},
		{"missingReturn", "fn f(x: bool) -> int:\n    if x:\n        return 1\n", false},
		{"bothReturns", "fn f(x: bool) -> int:\n    if x:\n        return 1\n    else:\n        return 2\n", true},
		{"arrayCovariance", "fn main():\n    let x = []string{\"a\"}\n    let y: []any = x\n", false},
		{"arrayDowncast", "fn main():\n    let x = []any{\"a\"}\n    let y: []int = x\n", false},
		{"typedLiteralMismatch", "fn main():\n    let x = []int{\"a\"}\n", false},
		{"nestedTypedLiteral", "fn main():\n    let x = [][]int{[]int{1}}\n    println(x[0][0])\n", true},
		{"stringIndex", "fn main():\n    let s = \"a\"\n    println(s[\"0\"])\n", false},
		{"separator", "fn main():\n    let x = 1 println(x)\n", false},
		{"shortShadow", "fn main():\n    let x = 1\n    if true:\n        x := 2\n        x += 1\n    println(x)\n", true},
		{"shortRedeclaration", "fn main():\n    var x = 1\n    x := 2\n", false},
		{"shortTarget", "fn main():\n    let x = [1]\n    x[0] := 2\n", false},
		{"aggregateMutation", "fn main():\n    let x = [1]\n    x[0] = 2\n", true},
		{"numericAliases", "fn f(x: int64, y: float) -> float64:\n    return x * y\nfn main():\n    println(f(2, 1.5))\n", true},
		{"mapKey", "fn main():\n    let m: map[string]int = {\"x\": 1}\n    println(mapHas(m, 1))\n", false},
		{"mapFallback", "fn main():\n    let m: map[string]int = {\"x\": 1}\n    println(mapGet(m, \"x\", \"bad\"))\n", false},
		{"NulEscape", "fn main():\n    println(\"\\x00\")\n", false},
		{"networkSignature", "fn main():\n    tcpPollMany([1], [1], \"bad\")\n", false},
		{"guiSignature", "fn main():\n    guiNativeOpen(\"title\", true, 20)\n", false},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			tokens, e := tj.Lex(tc.source)
			if e == nil {
				var p *tj.Program
				p, e = tj.Parse(tokens)
				if e == nil {
					e = tj.Check(p)
				}
			}
			if (e == nil) != tc.valid {
				t.Fatalf("valid=%v, got %v", tc.valid, e)
			}
		})
	}
}
