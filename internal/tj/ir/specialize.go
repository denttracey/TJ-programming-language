package ir

import (
	"fmt"
	"strconv"
	"strings"
)

// ClonePlan owns deterministic, module-local specialization cache. Only
// bounded acyclic scalar CFGs qualify; clones have a private reduced ABI.
// Caller argument evaluation and the public ABI are unchanged.
type ClonePlan struct {
	Candidates       map[string]*Function
	InlineCandidates map[string]*Function
	Keep             map[string][]int
	Clones           []*Function
	cache            map[string]string
	counts           map[string]int
	Signatures       map[string]Signature
	Reserved         map[string]bool
}

func NewClonePlan(candidates []*Function, signatures map[string]Signature) *ClonePlan {
	p := &ClonePlan{Candidates: map[string]*Function{}, InlineCandidates: map[string]*Function{}, Keep: map[string][]int{}, cache: map[string]string{}, counts: map[string]int{}, Signatures: signatures, Reserved: map[string]bool{}}
	for _, f := range candidates {
		if InlineCandidate(f) {
			p.InlineCandidates[f.Name] = f
		}
		if CloneCandidate(f) {
			p.Candidates[f.Name] = f
		}
	}
	return p
}

// Restrict to forward-edge CFGs without memory access, traps, or calls.
// Functions with branches are the target; straight-line templates use the
// existing, cheaper inline specialization.
func CloneCandidate(f *Function) bool {
	if len(f.Blocks) < 2 || len(f.Blocks) > 8 || f.Next > 48 || !ScalarType(f.Result()) {
		return false
	}
	for _, t := range f.Params() {
		if !ScalarType(t) {
			return false
		}
	}
	for i, b := range f.Blocks {
		for _, t := range b.End.Targets {
			if t <= i {
				return false
			}
		}
		for _, in := range b.Instructions {
			switch in.Op {
			case Const, Add, Sub, Mul, Neg, Not, Eq, Ne, Lt, Le, Gt, Ge, Phi, Poll:
			default:
				return false
			}
		}
	}
	return true
}

// compactClone removes unused parameters only after substitution and CFG
// pruning. All SSA definitions are densely renumbered, including phi inputs.
func compactClone(f *Function) (*Function, []int) {
	used := make([]bool, f.ParamCount())
	mark := func(v ValueID) {
		if v >= 0 && int(v) < len(used) {
			used[v] = true
		}
	}
	for _, b := range f.Blocks {
		for _, in := range b.Instructions {
			for _, a := range in.Args {
				mark(a)
			}
		}
		if b.End.Kind == "ret" || b.End.Kind == "cond" {
			mark(b.End.Value)
		}
	}
	out := *f
	out.types = nil
	out.operands = wordSlab[ValueID]{}
	out.predecessors = wordSlab[int]{}
	var params []Type
	out.Blocks = make([]Block, len(f.Blocks))
	ids := make([]ValueID, f.Next)
	var keep []int
	for i, t := range f.Params() {
		if used[i] {
			ids[ValueID(i)] = ValueID(len(keep))
			keep = append(keep, i)
			params = append(params, t)
		}
	}
	out.Signature = NewSignature(params, f.Result())
	out.Next = ValueID(len(keep))
	for _, b := range f.Blocks {
		for _, in := range b.Instructions {
			ids[in.ID] = out.Next
			out.Next++
		}
	}
	for bi, b := range f.Blocks {
		dst := &out.Blocks[bi]
		dst.End = b.End
		if b.End.Kind == "ret" || b.End.Kind == "cond" {
			dst.End.Value = ids[b.End.Value]
		}
		for _, in := range b.Instructions {
			in.ID = ids[in.ID]
			args := make([]ValueID, len(in.Args))
			for i, a := range in.Args {
				args[i] = ids[a]
			}
			in.Args = out.operands.copy(args)
			dst.Instructions = append(dst.Instructions, in)
		}
	}
	if err := out.VerifyFast(); err == nil {
		return &out, keep
	}
	keep = nil
	for i := range f.Params() {
		keep = append(keep, i)
	}
	return f, keep
}
func cloneWithConstants(f *Function, values map[int]Instruction) *Function {
	out := *f
	out.types = nil
	out.operands = wordSlab[ValueID]{}
	out.predecessors = wordSlab[int]{}
	out.Blocks = make([]Block, len(f.Blocks))
	remap := map[ValueID]ValueID{}
	for i := range f.Params() {
		remap[ValueID(i)] = ValueID(i)
	}
	for i := range f.Params() {
		if c, ok := values[i]; ok {
			c.ID = out.Next
			out.Next++
			remap[ValueID(i)] = c.ID
			out.Blocks[0].Instructions = append(out.Blocks[0].Instructions, c)
		}
	}
	for bi, b := range f.Blocks {
		dst := &out.Blocks[bi]
		dst.End = b.End
		for _, src := range b.Instructions {
			in := src
			in.Args = out.operands.copy(src.Args)
			for j, a := range in.Args {
				if v, ok := remap[a]; ok {
					in.Args[j] = v
				}
			}
			dst.Instructions = append(dst.Instructions, in)
		}
		if v, ok := remap[b.End.Value]; ok && (b.End.Kind == "ret" || b.End.Kind == "cond") {
			dst.End.Value = v
		}
	}
	if err := out.VerifyFast(); err != nil {
		return f
	}
	return out.ConditionalConstants()
}
func (p *ClonePlan) Rewrite(f *Function) *Function {
	if len(p.Candidates) == 0 {
		return f
	}
	constants := map[ValueID]Instruction{}
	for _, b := range f.Blocks {
		for _, in := range b.Instructions {
			if in.Op == Const {
				constants[in.ID] = in
			}
		}
	}
	var out *Function
	for bi, b := range f.Blocks {
		for ii, in := range b.Instructions {
			if in.Op != Call {
				continue
			}
			callee := p.Candidates[in.Literal]
			if callee == nil || callee.Name == f.Name {
				continue
			}
			values := map[int]Instruction{}
			var key strings.Builder
			key.WriteString(callee.Name)
			key.WriteByte(':')
			for j, a := range in.Args {
				if c, ok := constants[a]; ok && (c.Type() == Int || c.Type() == Bool) {
					values[j] = c
					fmt.Fprintf(&key, "%d=%s;", j, c.Literal)
				}
			}
			if len(values) == 0 {
				continue
			}
			k := key.String()
			name, seen := p.cache[k]
			if !seen {
				if len(p.Clones) >= 64 || p.counts[callee.Name] >= 4 {
					continue
				}
				clone := cloneWithConstants(callee, values)
				// Profitability: require a removed block (not merely a duplicate body).
				if len(clone.Blocks) >= len(callee.Blocks) {
					p.cache[k] = ""
					continue
				}
				index := len(p.Clones)
				for {
					name = "__tj_spec_" + strconv.Itoa(index)
					if _, ok := p.Signatures[name]; !ok && !p.Reserved[name] {
						break
					}
					index++
				}
				p.Reserved[name] = true
				clone, keep := compactClone(clone)
				p.Keep[name] = keep
				clone.Name = name
				p.Signatures[name] = clone.Signature
				p.Clones = append(p.Clones, clone)
				p.counts[callee.Name]++
				p.cache[k] = name
			}
			if name == "" {
				continue
			}
			if out == nil {
				copyF := *f
				copyF.operands = wordSlab[ValueID]{}
				copyF.predecessors = wordSlab[int]{}
				copyF.Blocks = append([]Block(nil), f.Blocks...)
				for i := range copyF.Blocks {
					copyF.Blocks[i].Instructions = append([]Instruction(nil), f.Blocks[i].Instructions...)
				}
				out = &copyF
			}
			out.Blocks[bi].Instructions[ii].Literal = name
			args := make([]ValueID, 0, len(p.Keep[name]))
			for _, i := range p.Keep[name] {
				args = append(args, in.Args[i])
			}
			out.Blocks[bi].Instructions[ii].Args = out.operands.copy(args)
		}
	}
	if out != nil {
		if err := out.VerifyFast(); err == nil {
			return out
		}
	}
	return f
}
