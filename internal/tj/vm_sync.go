package tj

// Interpreter fibers are stackful only inside the Go-based interpreter. The
// compiled TJ runtime uses its own pthread/GC implementation, not Go.
const (
	vmRunning = iota
	vmReady
	vmBlocked
	vmDone
)
const (
	vmMutex   = 1
	vmAtomic  = 2
	vmChannel = 3
)

type vmFiber struct {
	id       int64
	state    int
	order    uint64
	resume   chan bool
	finished chan struct{}
	wait     func() bool
	deadlock bool
	stacks   [][]TJValue
	frames   []TJValue
	calls    [][]TJValue
}
type vmCancelled struct{}
type vmSync struct {
	kind                         int
	locked, poisoned, closed     bool
	owner                        int64
	value                        int64
	capacity, waiters, receivers int
	sent, received               uint64
	values                       []TJValue
}

func (v *VM) readyFiber(f *vmFiber) { v.nextReady++; f.order = v.nextReady; f.state = vmReady }
func (v *VM) fibers(fn func(*vmFiber)) {
	fn(v.mainFiber)
	for _, t := range v.tasks {
		fn(t.fiber)
	}
}
func (v *VM) nextFiber() *vmFiber {
	var next *vmFiber
	v.fibers(func(f *vmFiber) {
		if f.state == vmBlocked && f.wait != nil && (f.wait() || v.fiberCancelled(f)) {
			v.readyFiber(f)
		}
		if f.state == vmReady && (next == nil || f.order < next.order) {
			next = f
		}
	})
	return next
}
func (v *VM) dispatchFiber(f *vmFiber) { v.currentFiber = f; f.state = vmRunning; f.resume <- true }
func (v *VM) switchFiber(next *vmFiber) {
	current := v.currentFiber
	if current == next {
		current.state = vmRunning
		return
	}
	v.dispatchFiber(next)
	if !<-current.resume {
		panic(vmCancelled{})
	}
}
func (v *VM) yieldFiber() {
	current := v.currentFiber
	v.readyFiber(current)
	if f := v.nextFiber(); f != nil {
		v.switchFiber(f)
	}
}
func (v *VM) fiberCancelled(f *vmFiber) bool { t := v.tasks[f.id]; return t != nil && t.cancelled }
func (v *VM) waitFiber(ready func() bool, p Pos) error {
	f := v.currentFiber
	for !ready() {
		if v.fiberCancelled(f) {
			return diag(p, "task cancelled")
		}
		f.wait = ready
		f.state = vmBlocked
		next := v.nextFiber()
		if next == nil {
			f.state = vmRunning
			f.wait = nil
			return diag(p, "TJ task deadlock: no runnable fiber")
		}
		v.switchFiber(next)
		f.wait = nil
		if f.deadlock {
			f.deadlock = false
			return diag(p, "TJ task deadlock: no runnable fiber")
		}
	}
	return nil
}
func (v *VM) createTask(id int64, name string, arg TJValue, p Pos) {
	f := &vmFiber{id: id, resume: make(chan bool), finished: make(chan struct{})}
	t := &vmTask{function: name, arg: arg, fiber: f}
	v.readyFiber(f)
	v.tasks[id] = t
	go func() {
		defer close(f.finished)
		defer func() {
			if x := recover(); x != nil {
				if _, ok := x.(vmCancelled); !ok {
					panic(x)
				}
			}
		}()
		if !<-f.resume {
			return
		}
		t.result, t.err = v.call(t.function, []TJValue{t.arg}, p)
		t.arg = NullValue()
		t.done = true
		f.state = vmDone
		for _, s := range v.syncObjects {
			if s.kind == vmMutex && s.locked && s.owner == f.id {
				s.locked = false
				s.poisoned = true
			}
		}
		next := v.nextFiber()
		if next == nil {
			v.fibers(func(other *vmFiber) {
				if other.state == vmBlocked && (next == nil || other.id < next.id) {
					next = other
				}
			})
			if next == nil {
				panic("TJ VM lost scheduler owner")
			}
			next.deadlock = true
		}
		v.dispatchFiber(next)
	}()
}
func (v *VM) cancelTasks() {
	// Run returns only on the main fiber. Every remaining worker is suspended
	// or has finished; cancellation unwinds its own captured frames.
	for _, t := range v.tasks {
		if !t.done {
			close(t.fiber.resume)
		}
		<-t.fiber.finished
	}
	v.tasks = nil
}
func (v *VM) newSync(kind int) (int64, *vmSync) {
	if len(v.syncObjects) >= 128 {
		return 0, nil
	}
	if v.syncObjects == nil {
		v.syncObjects = map[int64]*vmSync{}
	}
	if v.nextSync == 0 {
		v.nextSync = 1 << 40
	}
	v.nextSync++
	id := v.nextSync
	s := &vmSync{kind: kind}
	v.syncObjects[id] = s
	return id, s
}
func (v *VM) syncWait(s *vmSync, p Pos, ready func() bool) error {
	s.waiters++
	defer func() { s.waiters-- }()
	return v.waitFiber(ready, p)
}
func (v *VM) callSync(name string, spec syncBuiltinSpec, args []TJValue, p Pos) (TJValue, error) {
	fail := func(s string) (TJValue, error) { return NullValue(), diag(p, "%s", s) }
	if len(args) != len(spec.params) {
		return fail("invalid synchronization arguments")
	}
	for i, t := range spec.params {
		if checkTJValueType(v.memory, args[i], t) != nil {
			return fail("invalid synchronization argument type")
		}
	}
	switch name {
	case "taskCancel":
		if args[0].I <= 0 {
			return fail("invalid task handle")
		}
		t := v.tasks[args[0].I]
		if t == nil || t.done {
			return BoolValue(false), nil
		}
		t.cancelled = true
		return BoolValue(true), nil
	case "taskCancelled":
		t := v.tasks[v.currentFiber.id]
		return BoolValue(t != nil && t.cancelled), nil
	case "mutexCreate", "atomicInt", "channelCreate":
		kind := vmMutex
		if name == "atomicInt" {
			kind = vmAtomic
		}
		if name == "channelCreate" {
			kind = vmChannel
			if args[0].I < 0 || args[0].I > 4096 {
				return fail("invalid channel capacity")
			}
		}
		id, s := v.newSync(kind)
		if s == nil {
			return fail("synchronization handle limit")
		}
		if kind == vmAtomic {
			s.value = args[0].I
		}
		if kind == vmChannel {
			s.capacity = int(args[0].I)
		}
		return IntValue(id), nil
	}
	id := args[0].I
	s := v.syncObjects[id]
	if s == nil {
		return fail("invalid synchronization handle")
	}
	switch name {
	case "mutexLock", "mutexUnlock", "mutexDestroy":
		if s.kind != vmMutex {
			return fail("invalid mutex handle")
		}
		owner := v.currentFiber.id
		switch name {
		case "mutexLock":
			if s.locked && s.owner == owner {
				return fail("mutex is not recursive")
			}
			if e := v.syncWait(s, p, func() bool { return !s.locked || s.poisoned }); e != nil {
				return NullValue(), e
			}
			if s.poisoned {
				return fail("mutex owner exited while locked")
			}
			s.locked = true
			s.owner = owner
		case "mutexUnlock":
			if !s.locked || s.owner != owner {
				return fail("mutex unlock by non-owner")
			}
			s.locked = false
		case "mutexDestroy":
			if s.locked || s.waiters != 0 {
				return fail("busy mutex")
			}
			delete(v.syncObjects, id)
		}
		return BoolValue(true), nil
	case "atomicLoad", "atomicAdd", "atomicStore", "atomicDestroy":
		if s.kind != vmAtomic {
			return fail("invalid atomic handle")
		}
		switch name {
		case "atomicLoad":
			return IntValue(s.value), nil
		case "atomicAdd":
			s.value += args[1].I
			return IntValue(s.value), nil
		case "atomicStore":
			s.value = args[1].I
		case "atomicDestroy":
			delete(v.syncObjects, id)
		}
		return BoolValue(true), nil
	case "channelSend", "channelReceive", "channelReceiveInt", "channelReceiveString", "channelClose", "channelDestroy":
		if s.kind != vmChannel {
			return fail("invalid channel handle")
		}
		switch name {
		case "channelSend":
			if s.capacity > 0 {
				if e := v.syncWait(s, p, func() bool { return s.closed || len(s.values) < s.capacity }); e != nil {
					return NullValue(), e
				}
				if s.closed {
					return fail("send on closed channel")
				}
				s.values = append(s.values, args[1])
				return BoolValue(true), nil
			}
			if e := v.syncWait(s, p, func() bool { return s.closed || (s.receivers > 0 && len(s.values) == 0) }); e != nil {
				return NullValue(), e
			}
			if s.closed {
				return fail("send on closed channel")
			}
			if s.sent == ^uint64(0) {
				return fail("channel sequence exhausted")
			}
			s.sent++
			ticket := s.sent
			s.values = append(s.values, args[1])
			if e := v.syncWait(s, p, func() bool { return s.closed || s.received >= ticket }); e != nil {
				if s.received < ticket && len(s.values) > 0 {
					s.values[0] = NullValue()
					s.values = s.values[:0]
				}
				return NullValue(), e
			}
			if s.received < ticket {
				return fail("send on closed channel")
			}
			return BoolValue(true), nil
		case "channelReceive", "channelReceiveInt", "channelReceiveString":
			s.receivers++
			e := v.syncWait(s, p, func() bool { return s.closed || len(s.values) > 0 })
			s.receivers--
			if e != nil {
				return NullValue(), e
			}
			if len(s.values) == 0 {
				return fail("receive on closed empty channel")
			}
			value := s.values[0]
			s.values[0] = NullValue()
			s.values = s.values[1:]
			if s.capacity == 0 {
				s.received = s.sent
			}
			if name == "channelReceiveInt" && value.Tag != ValueInt {
				return fail("channel message is not int")
			}
			if name == "channelReceiveString" && value.Tag != ValueString {
				return fail("channel message is not string")
			}
			return value, nil
		case "channelClose":
			if s.closed {
				return fail("channel already closed")
			}
			s.closed = true
			if s.capacity == 0 {
				s.values = nil
			}
			return BoolValue(true), nil
		case "channelDestroy":
			if !s.closed || len(s.values) > 0 || s.waiters > 0 || s.receivers > 0 {
				return fail("channel must be closed, drained and idle")
			}
			delete(v.syncObjects, id)
			return BoolValue(true), nil
		}
	}
	return fail("unknown synchronization builtin")
}
