package tj

import (
	"fmt"
	"testing"
)

func TestCanonicalSourceTypeNodes(t *testing.T) {
	var p sourceTypePool
	d := map[string]map[string]string{"pkgA__Record": {}, "pkgB__Record": {}}
	id := p.intern("[]map[string][]pkgA__Record")
	outer := p.node(id)
	middle := p.node(outer.Element)
	inner := p.node(middle.Element)
	if outer.Kind != sourceArray || middle.Kind != sourceMap || inner.Kind != sourceArray || p.spelling(middle.Key) != "string" || p.spelling(inner.Element) != "pkgA__Record" {
		t.Fatalf("incorrect structural graph: %+v %+v %+v", outer, middle, inner)
	}
	if id != p.intern("[]map[string][]pkgA__Record") || id == p.intern("[]map[string][]pkgB__Record") || !p.known(id, d) {
		t.Fatal("type identity or nominal isolation")
	}
	for _, bad := range []string{"[]void", "map[string]void", "map[[]int]string", "map[map[string]int]string", "[]Missing"} {
		if p.known(p.intern(bad), d) {
			t.Fatalf("accepted %s", bad)
		}
	}
	if p.intern("[]int") == p.intern("[]float64") {
		t.Fatal("collapsed invariant arrays")
	}
}

func TestTupleUnpackParserOwnership(t *testing.T) {
	ts, e := Lex("let a,b = pair()\n")
	if e != nil {
		t.Fatal(e)
	}
	raw, e := newTemplateContext().tupleSugar(ts)
	if e != nil {
		t.Fatal(e)
	}
	if len(raw) != len(ts) {
		t.Fatal("destructuring still rewrites tokens")
	}
	for i := range ts {
		if raw[i] != ts[i] {
			t.Fatal("destructuring changed token")
		}
	}
	p := Parser{ts: raw}
	s, e := p.statement()
	if e != nil {
		t.Fatal(e)
	}
	unpack, ok := s.(tupleUnpackStmt)
	if !ok || len(unpack.Targets) != 2 {
		t.Fatalf("expected parser-owned tuple node: %#v", s)
	}
	lowered := appendParsedStatement(nil, s)
	if len(lowered) != 3 {
		t.Fatal("expected one temporary and two declarations")
	}
	if _, ok := lowered[0].(VarDecl).Value.(Call); !ok {
		t.Fatal("RHS not preserved")
	}
}

func TestStructuralGenericInstanceNodes(t *testing.T) {
	var p sourceTypePool
	instance := func(owner string, args ...string) string {
		name := fmt.Sprintf("__tj_local_template_%d_%s", len(owner), owner)
		for _, a := range args {
			name += fmt.Sprintf("_%x", a)
		}
		return name
	}
	owner := namespaceSymbol("alpha", "Box")
	other := namespaceSymbol("beta", "Box")
	box := instance(owner, "[]map[string]int")
	id := p.intern(box)
	if n := p.node(id); n.Kind != sourceGenericInstance || n.Owner != owner {
		t.Fatalf("instance shape %+v", n)
	}
	args := p.argumentIDs(id)
	if len(args) != 1 || p.node(args[0]).Kind != sourceArray || p.node(p.node(args[0]).Element).Kind != sourceMap {
		t.Fatal("lost nested type graph")
	}
	if id == p.intern(instance(other, "[]map[string]int")) || id != p.intern(box) {
		t.Fatal("namespace isolation or repeated identity")
	}
	callable := p.intern(instance("Callable", box, "string"))
	tuple := p.intern(instance("Tuple", "int", box))
	sum := p.intern(fmt.Sprintf("__tj_local_generic_Result_%x_%x", box, "string"))
	if p.node(callable).Kind != sourceCallable || p.argumentIDs(callable)[0] != id || p.node(tuple).Kind != sourceTuple || p.argumentIDs(tuple)[1] != id || p.node(sum).Kind != sourceSum || p.argumentIDs(sum)[0] != id {
		t.Fatal("structural argument IDs not preserved")
	}
	if p.node(p.intern(box+"_arguments")).Kind != sourceNominal {
		t.Fatal("synthetic witness misclassified")
	}
	if p.node(p.intern("__tj_local_template_999999999999999999999_X_61")).Kind != sourceNominal {
		t.Fatal("malformed spelling accepted")
	}
	if !p.known(id, map[string]map[string]string{box: {}}) {
		t.Fatal("legacy declaration lookup")
	}
}

func TestGenericTypePatternSlotsAndSymbols(t *testing.T) {
	tokens := func(s string) []Token {
		ts, e := Lex(s)
		if e != nil {
			t.Fatal(e)
		}
		for len(ts) > 0 && (ts[len(ts)-1].Kind == "EOF" || ts[len(ts)-1].Kind == "NEWLINE") {
			ts = ts[:len(ts)-1]
		}
		return ts
	}
	f := tokens("map[string][]Option[T]")
	a := tokens("map[string][]int64?")
	evidence, ok := inferenceMatch(f, a, map[string]int{"T": 2})
	if !ok || len(evidence) != 1 || evidence[0].slot != 2 || typeKey(evidence[0].typ) != "int64" {
		t.Fatalf("pattern evidence %#v %t", evidence, ok)
	}
	_, ok = inferenceMatch(f, tokens("map[int][]int?"), map[string]int{"T": 2})
	if ok {
		t.Fatal("mismatched key accepted")
	}
	var c checker
	c.push()
	if e := c.declare("value", "int", Pos{}, false); e != nil {
		t.Fatal(e)
	}
	outer, _ := c.findSymbol("value")
	c.push()
	if e := c.declare("value", "string", Pos{}, true); e != nil {
		t.Fatal(e)
	}
	inner, _ := c.findSymbol("value")
	c.pop()
	restored, _ := c.findSymbol("value")
	if inner.id == outer.id || restored.id != outer.id || !inner.mutable || outer.mutable {
		t.Fatal("symbol identity or scope restoration")
	}
	ts := tokens("fn make[T](value: T) -> Record:\n    return Record{T: 42}\n")
	ctx := newTemplateContext()
	if _, e := ctx.collect(ts); e != nil {
		t.Fatal(e)
	}
	d := ctx.defs["make"]
	for i, tok := range d.body {
		if tok.Text == "T" && i > 0 && d.body[i-1].Kind == "{" && d.refs[i] != 0 {
			t.Fatal("literal field rebound as type")
		}
	}
}
