package tj

import (
	"encoding/hex"
	"strconv"
	"strings"
)

// Compilation-local type identity. Nominal names are already namespace-resolved.
// Spelling is retained for diagnostics and legacy lowering.
type sourceTypeID int
type sourceTypeKind uint8

const (
	sourceInvalid sourceTypeKind = iota
	sourcePrimitive
	sourceNominal
	sourceArray
	sourceMap
	sourceGenericInstance
	sourceCallable
	sourceTuple
	sourceSum
	sourceArgumentList
)

type sourceTypeNode struct {
	Kind         sourceTypeKind
	Name         string
	Owner        string
	Args         sourceTypeID
	Key, Element sourceTypeID
}
type sourceInstanceDescriptor struct {
	Kind      sourceTypeKind
	Owner     string
	Arguments []string
}

type sourceTypePool struct {
	registered map[string]sourceInstanceDescriptor
	decodeABI  bool
	nodes      []sourceTypeNode
	names      []string
	byNode     map[sourceTypeNode]sourceTypeID
	bySpelling map[string]sourceTypeID
}

func (p *sourceTypePool) publish(n sourceTypeNode, spelling string) sourceTypeID {
	if p.byNode == nil {
		p.nodes = []sourceTypeNode{{}}
		p.names = []string{""}
		p.byNode = make(map[sourceTypeNode]sourceTypeID)
		p.bySpelling = make(map[string]sourceTypeID)
	}
	id, ok := p.byNode[n]
	if !ok {
		id = sourceTypeID(len(p.nodes))
		p.nodes = append(p.nodes, n)
		p.names = append(p.names, spelling)
		p.byNode[n] = id
	}
	if spelling != "" {
		p.bySpelling[spelling] = id
	}
	return id
}

// Balanced brackets represent nested components, even when validation later
// rejects a compound key under the existing map-key rules.
func sourceMapClose(t string) int {
	depth := 1
	for i := 4; i < len(t); i++ {
		switch t[i] {
		case '[':
			depth++
		case ']':
			depth--
			if depth == 0 {
				return i
			}
		}
	}
	return -1
}

// Decode the existing internal ABI spelling at the boundary. Only complete
// encodings are accepted; synthetic argument witnesses remain nominal.
// The decoded owner includes namespace identity, and argument IDs form an
// immutable, interned ordered list. No generated ABI names are changed.
func sourceInstance(t string) (sourceTypeKind, string, []string) {
	const templatePrefix = "__tj_local_template_"
	const sumPrefix = "__tj_local_generic_"
	var owner, encoded string
	kind := sourceGenericInstance
	if strings.HasPrefix(t, templatePrefix) {
		rest := strings.TrimPrefix(t, templatePrefix)
		sep := strings.IndexByte(rest, '_')
		if sep < 1 {
			return 0, "", nil
		}
		n, err := strconv.Atoi(rest[:sep])
		rest = rest[sep+1:]
		if err != nil || n < 1 || n >= len(rest) || rest[n] != '_' {
			return 0, "", nil
		}
		owner, encoded = rest[:n], rest[n+1:]
		if owner == "Callable" || strings.HasPrefix(owner, "__tj_local_callable_type_") {
			kind = sourceCallable
		}
		if owner == "Tuple" || strings.HasPrefix(owner, "__tj_local_tuple_type_") {
			kind = sourceTuple
		}
	} else if strings.HasPrefix(t, sumPrefix) {
		rest := strings.TrimPrefix(t, sumPrefix)
		sep := strings.IndexByte(rest, '_')
		if sep < 1 {
			return 0, "", nil
		}
		owner, encoded = rest[:sep], rest[sep+1:]
		if owner != "Result" && owner != "Option" {
			return 0, "", nil
		}
		kind = sourceSum
		if owner == "Option" {
			if !strings.HasSuffix(encoded, "_") {
				return 0, "", nil
			}
			encoded = strings.TrimSuffix(encoded, "_")
		}
	} else {
		return 0, "", nil
	}
	parts := strings.Split(encoded, "_")
	if len(parts) > 256 || (kind == sourceSum && ((owner == "Option" && len(parts) != 1) || (owner == "Result" && len(parts) != 2))) {
		return 0, "", nil
	}
	args := make([]string, 0, len(parts))
	for _, part := range parts {
		raw, err := hex.DecodeString(part)
		if err != nil || len(raw) == 0 {
			return 0, "", nil
		}
		args = append(args, string(raw))
	}
	if kind == sourceCallable && strings.HasSuffix(owner, "_void") {
		if args[len(args)-1] != "int" {
			return 0, "", nil
		}
		args[len(args)-1] = "void"
	}
	return kind, owner, args
}

func (p *sourceTypePool) argumentIDs(id sourceTypeID) []sourceTypeID {
	var out []sourceTypeID
	for list := p.node(id).Args; list != 0; {
		n := p.node(list)
		if n.Kind != sourceArgumentList {
			break
		}
		out = append(out, n.Key)
		list = n.Element
	}
	return out
}

func (p *sourceTypePool) intern(t string) sourceTypeID {
	if t == "" {
		return 0
	}
	if id, ok := p.bySpelling[t]; ok {
		return id
	}
	n := sourceTypeNode{Kind: sourceNominal, Name: t}
	switch {
	case strings.HasPrefix(t, "[]"):
		n = sourceTypeNode{Kind: sourceArray, Element: p.intern(t[2:])}
	case strings.HasPrefix(t, "map["):
		end := sourceMapClose(t)
		if end < 0 {
			return 0
		}
		n = sourceTypeNode{Kind: sourceMap, Key: p.intern(t[4:end]), Element: p.intern(t[end+1:])}
	default:
		kind, owner, args := sourceTypeKind(0), "", []string(nil)
		if shape, ok := p.registered[t]; ok {
			kind, owner, args = shape.Kind, shape.Owner, shape.Arguments
		} else if p.registered == nil || p.decodeABI {
			kind, owner, args = sourceInstance(t)
		}
		if kind != 0 {
			// Nominal identity is the resolved owner plus ordered child IDs;
			// the ABI spelling is retained only in the spelling index.
			n.Kind, n.Owner, n.Name = kind, owner, ""
			for i := len(args) - 1; i >= 0; i-- {
				id := p.intern(args[i])
				n.Args = p.publish(sourceTypeNode{Kind: sourceArgumentList, Key: id, Element: n.Args}, "")
			}
		}
		switch t {
		case "int8", "int16", "int32", "uint8", "uint16", "uint32", "uint64", "int", "int64", "float64", "float", "bool", "string", "bytes", "bytearray", "any", "void", "Task", "Error":
			n.Kind = sourcePrimitive
		}
	}
	return p.publish(n, t)
}
func (p *sourceTypePool) spelling(id sourceTypeID) string {
	if id <= 0 || int(id) >= len(p.names) {
		return ""
	}
	return p.names[id]
}
func (p *sourceTypePool) known(id sourceTypeID, declarations map[string]map[string]string) bool {
	if id <= 0 || int(id) >= len(p.nodes) {
		return false
	}
	n := p.nodes[id]
	switch n.Kind {
	case sourcePrimitive:
		return true
	case sourceNominal, sourceGenericInstance, sourceCallable, sourceTuple, sourceSum:
		_, ok := declarations[p.spelling(id)]
		return ok
	case sourceArray:
		return !fixedSource(p.spelling(n.Element)) && p.spelling(n.Element) != "void" && p.known(n.Element, declarations)
	case sourceMap:
		switch p.spelling(n.Key) {
		case "string", "int", "bool", "any", "float64", "bytes":
		default:
			return false
		}
		return !fixedSource(p.spelling(n.Element)) && p.spelling(n.Element) != "void" && p.known(n.Element, declarations)
	}
	return false
}

func (p *sourceTypePool) node(id sourceTypeID) sourceTypeNode {
	if id <= 0 || int(id) >= len(p.nodes) {
		return sourceTypeNode{}
	}
	return p.nodes[id]
}
