package tj

import "testing"

func TestTemplateASTSpecializationAvoidsBodyTokens(t *testing.T) {
	tokens, err := Lex("fn shadow[T](T:T)->T:\n    let x:T=T\n    return x\nfn main():\n    println(shadow[int](42),shadow[string](\"ok\"))\n")
	if err != nil {
		t.Fatal(err)
	}
	c := newTemplateContext()
	out, err := c.expand(tokens)
	if err != nil {
		t.Fatal(err)
	}
	if c.defs["shadow"].ast == nil || len(c.astPending) != 2 {
		t.Fatalf("AST specializations missing: %d", len(c.astPending))
	}
	for i, s := range c.astPending {
		f := s.(FnDecl)
		expected := []string{"int", "string"}[i]
		if f.Params[0].Name != "T" || f.Params[0].Type != expected || f.Ret != expected {
			t.Fatalf("value/type identity lost: %+v", f)
		}
		for j := 0; j+1 < len(out); j++ {
			if out[j].Kind == "fn" && out[j+1].Text == f.Name {
				t.Fatal("specialization body was rendered as tokens")
			}
		}
	}
}

func TestRegisteredStructuralInstanceIdentity(t *testing.T) {
	a := sourceInstanceDescriptor{Kind: sourceGenericInstance, Owner: "qualified.Box", Arguments: []string{"[]int"}}
	b := sourceInstanceDescriptor{Kind: sourceGenericInstance, Owner: "other.Box", Arguments: []string{"[]int"}}
	p := sourceTypePool{registered: map[string]sourceInstanceDescriptor{"opaqueA": a, "opaqueB": a, "opaqueC": b}}
	id := p.intern("opaqueA")
	if id != p.intern("opaqueB") || id == p.intern("opaqueC") || p.nodes[id].Kind != sourceGenericInstance {
		t.Fatal("structural identity depends on spelling or ignores owner")
	}
}

func TestExactRecursiveAndAggregateAST(t *testing.T) {
	ts, err := Lex("struct Chain[T]:\n    value:T\n    next:[]Chain[T]\nfn repeat[T](v:T,n:int)->T:\n    if n==0:\n        return v\n    return repeat[T](v,n-1)\nfn main():\n    let c:Chain[int]=Chain[int]{value:1,next:[]Chain[int]{}}\n    println(repeat[int](c.value,2))\n")
	if err != nil {
		t.Fatal(err)
	}
	c := newTemplateContext()
	out, err := c.expand(ts)
	if err != nil {
		t.Fatal(err)
	}
	if len(c.astPending) != 2 {
		t.Fatalf("expected two AST declarations, got %d", len(c.astPending))
	}
	for _, decl := range c.astPending {
		var name string
		switch d := decl.(type) {
		case StructDecl:
			name = d.Name
			if d.Fields[1].Type != "[]"+name {
				t.Fatal("recursive field was not bound")
			}
		case FnDecl:
			name = d.Name
		default:
			t.Fatal("unexpected declaration")
		}
		for j := 0; j+1 < len(out); j++ {
			if (out[j].Kind == "fn" || out[j].Kind == "struct") && out[j+1].Text == name {
				t.Fatalf("body token specialization: %s", name)
			}
		}
	}
}

func TestNestedSumDescriptorIdentity(t *testing.T) {
	ts, err := Lex("struct Box[T]:\n    value:T\nfn main():\n    let x:Box[Option[int]]=Box[Option[int]]{value:Option[int].Some(1)}\n")
	if err != nil {
		t.Fatal(err)
	}
	c := newTemplateContext()
	if _, err = c.expand(ts); err != nil {
		t.Fatal(err)
	}
	p := sourceTypePool{registered: c.shapes}
	for name, shape := range c.shapes {
		if shape.Owner == "Box" {
			args := p.argumentIDs(p.intern(name))
			if len(args) != 1 || p.node(args[0]).Kind != sourceSum {
				t.Fatalf("nested sum did not retain structural identity: %+v", shape)
			}
			return
		}
	}
	t.Fatal("missing Box instance descriptor")
}

func TestDependentASTApplications(t *testing.T) {
	src := "struct Box[T]:\n    value:T\nfn identity[T](v:T)->T:\n    return v\nfn wrap[T](T:T)->Box[T]:\n    return Box[T]{value:identity[T](T)}\nfn main():\n    let b=wrap[int](42)\n    println(b.value)\n"
	ts, err := Lex(src)
	if err != nil {
		t.Fatal(err)
	}
	c := newTemplateContext()
	out, err := c.expand(ts)
	if err != nil {
		t.Fatal(err)
	}
	if len(c.defs["wrap"].dependencies) != 3 || len(c.astPending) != 3 {
		t.Fatalf("dependent AST applications not retained: %+v, %d", c.defs["wrap"].dependencies, len(c.astPending))
	}
	for _, st := range c.astPending {
		if f, ok := st.(FnDecl); ok {
			for j := 0; j+1 < len(out); j++ {
				if out[j].Kind == "fn" && out[j+1].Text == f.Name {
					t.Fatalf("rendered specialization body: %s", f.Name)
				}
			}
		}
	}
	pr, err := Parse(ts)
	if err != nil {
		t.Fatal(err)
	}
	if err = Check(pr); err != nil {
		t.Fatal(err)
	}
}

func TestSourceRegistryDoesNotDecodeABI(t *testing.T) {
	const name = "__tj_local_template_5_Tuple_696e74_696e74"
	p := sourceTypePool{registered: map[string]sourceInstanceDescriptor{}}
	if p.node(p.intern(name)).Kind != sourceNominal {
		t.Fatal("unexpected implicit ABI decoding")
	}
	q := sourceTypePool{registered: map[string]sourceInstanceDescriptor{}, decodeABI: true}
	if q.node(q.intern(name)).Kind != sourceTuple {
		t.Fatal("explicit legacy decoder failed")
	}
}
