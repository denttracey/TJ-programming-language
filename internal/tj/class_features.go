package tj

// Traits are stateless method mixins, expanded after module loading. Interface
// contracts are nominal and checked against every concrete implementation,
// including subclasses. Both features use the existing native object ABI.
func prepareClassFeatures(p *Program) error {
	types := map[string]ClassDecl{}
	for _, s := range p.Stmts {
		if cl, ok := s.(ClassDecl); ok {
			if _, exists := types[cl.Name]; exists {
				return diag(cl.At(), "duplicate class, interface or trait %s", cl.Name)
			}
			types[cl.Name] = cl
		}
	}
	out := make([]Stmt, 0, len(p.Stmts))
	for _, s := range p.Stmts {
		cl, ok := s.(ClassDecl)
		if !ok {
			out = append(out, s)
			continue
		}
		own := map[string]bool{}
		for _, m := range cl.Methods {
			if own[m.Fn.Name] {
				return diag(m.Fn.At(), "duplicate method %s.%s", cl.Name, m.Fn.Name)
			}
			own[m.Fn.Name] = true
		}
		if cl.Flavor == "trait" {
			continue
		}
		if cl.Flavor == "interface" {
			out = append(out, cl)
			continue
		}
		contributed := map[string]string{}
		seen := map[string]bool{}
		for _, name := range cl.Traits {
			tr, found := types[name]
			if !found || tr.Flavor != "trait" {
				return diag(cl.At(), "unknown trait %s", name)
			}
			if seen[name] {
				return diag(cl.At(), "duplicate trait %s", name)
			}
			seen[name] = true
			for _, m := range tr.Methods {
				method := m.Fn.Name
				if own[method] {
					continue
				}
				if prev, exists := contributed[method]; exists {
					return diag(cl.At(), "trait conflict for %s: %s and %s; define an explicit override", method, prev, name)
				}
				contributed[method] = name
				m.Fn.Params = append([]Param(nil), m.Fn.Params...)
				m.Fn.Params[0].Type = cl.Name
				// Checking rewrites match nodes for this concrete receiver.
				// Each trait use needs its own body and symbol annotations.
				for i := range m.Fn.Params {
					m.Fn.Params[i].Binding = new(int)
				}
				m.Fn.Body = cloneTemplateStmts(m.Fn.Body, nil)
				cl.Methods = append(cl.Methods, m)
			}
		}
		cl.Traits = nil // lowering is idempotent when Check is called again
		out = append(out, cl)
	}
	p.Stmts = out
	return nil
}

func implementsInterface(classes map[string]ClassDecl, child, contract string) bool {
	if classes[contract].Flavor != "interface" {
		return false
	}
	seen := map[string]bool{}
	for child != "" && !seen[child] {
		seen[child] = true
		cl, ok := classes[child]
		if !ok || cl.Flavor == "interface" {
			return false
		}
		for _, name := range cl.Interfaces {
			if name == contract {
				return true
			}
		}
		child = cl.Parent
	}
	return false
}
func (c *checker) validateContracts() error {
	for name, cl := range c.classes {
		if cl.Flavor == "interface" {
			continue
		}
		for _, m := range cl.Methods {
			if m.Fn.Name == "init" {
				continue
			}
			_, parent, found := c.classMethod(cl.Parent, m.Fn.Name)
			if !found || (m.Static && parent.Static) {
				continue
			}
			if m.Static != parent.Static || m.Visibility != parent.Visibility || m.Visibility == "private" ||
				len(m.Fn.Params) != len(parent.Fn.Params) || c.types.intern(m.Fn.Ret) != c.types.intern(parent.Fn.Ret) {
				return diag(m.Fn.At(), "invalid override %s.%s: expected matching public or protected instance method signature", name, m.Fn.Name)
			}
			for i := 1; i < len(m.Fn.Params); i++ {
				if c.types.intern(m.Fn.Params[i].Type) != c.types.intern(parent.Fn.Params[i].Type) {
					return diag(m.Fn.At(), "invalid override %s.%s: parameter type mismatch", name, m.Fn.Name)
				}
			}
		}
		seen := map[string]bool{}
		for _, iface := range cl.Interfaces {
			if seen[iface] {
				return diag(cl.At(), "duplicate interface %s", iface)
			}
			seen[iface] = true
			if c.classes[iface].Flavor != "interface" {
				return diag(cl.At(), "unknown interface %s", iface)
			}
		}
		for contract, iface := range c.classes {
			if iface.Flavor != "interface" || !implementsInterface(c.classes, name, contract) {
				continue
			}
			for _, required := range iface.Methods {
				_, actual, ok := c.classMethod(name, required.Fn.Name)
				if !ok || actual.Static || actual.Visibility != "public" || actual.Fn.Ret != required.Fn.Ret || len(actual.Fn.Params) != len(required.Fn.Params) {
					return diag(cl.At(), "%s does not satisfy interface %s: %s", name, contract, required.Fn.Name)
				}
				for i := 1; i < len(required.Fn.Params); i++ {
					if actual.Fn.Params[i].Type != required.Fn.Params[i].Type {
						return diag(cl.At(), "%s does not satisfy interface %s: %s parameter type", name, contract, required.Fn.Name)
					}
				}
			}
		}
	}
	return nil
}

// Virtual dispatch is needed only for an implementation with a distinct
// overriding descendant. Inherited methods use the owning implementation's
// dispatcher. Constructors and static members remain direct.
func virtualMethodSymbol(classes map[string]ClassDecl, owner, method string) string {
	if method == "init" {
		return ""
	}
	for name, cl := range classes {
		if name == owner || cl.Flavor != "class" {
			continue
		}
		for parent := cl.Parent; parent != ""; parent = classes[parent].Parent {
			if parent != owner {
				continue
			}
			for _, m := range cl.Methods {
				if m.Fn.Name == method && !m.Static {
					return "__tj_local_virtual_" + owner + "_" + method
				}
			}
			break
		}
	}
	return ""
}
func concreteDispatchTarget(classes map[string]ClassDecl, child, base string, iface bool) bool {
	if iface {
		return implementsInterface(classes, child, base)
	}
	for current := child; current != ""; current = classes[current].Parent {
		if current == base {
			return classes[child].Flavor == "class"
		}
	}
	return false
}

const directMethodPrefix = "__tj_local_direct_"
