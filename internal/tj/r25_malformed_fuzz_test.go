package tj

import "testing"

// Exercise the actual frontend, not just the sugar token transforms. Malformed
// programs may return diagnostics, but must not panic or escape parser bounds.
func FuzzR25MalformedFrontend(f *testing.F) {
	for _, source := range []string{
		"fn main():\n    println(1)\n",
		"fn main():\n    let x = [1,\n",
		"fn f[T](x:T)->T:\n    return x\nfn main():\n    f[int](1)\n",
		"fn main():\n    let x = \"unterminated\n",
		"fn main():\n    if true:\n        return\n    else:\n",
		"fn main():\n    let x = \x00\n",
		"struct A:\n    x: []map[string]A\n",
	} {
		f.Add(source)
	}
	f.Fuzz(func(t *testing.T, source string) {
		if len(source) > 4096 {
			t.Skip()
		}
		tokens, err := Lex(source)
		if err != nil {
			return
		}
		program, err := Parse(tokens)
		if err != nil {
			return
		}
		_ = Check(program)
	})
}
