package tj

import "testing"

func TestVMQueuedTasksAndRoots(t *testing.T) {
	src := `import "native/concurrency"
fn worker(items: []int) -> int:
    push(items, 7)
    return len(items)
fn square(n: int) -> int:
    return n * n
var values: []int = []int{}
let a = spawn(worker, values)
let b = spawn(worker, values)
let c = spawn(square, 9)
taskYield()
let first = join(a)
let second = join(b)
let third = join(c)
let total = len(values)
`
	tokens, err := Lex(src)
	if err != nil {
		t.Fatal(err)
	}
	p, err := Parse(tokens)
	if err != nil {
		t.Fatal(err)
	}
	if err = Check(p); err != nil {
		t.Fatal(err)
	}
	bc, err := Compile(p)
	if err != nil {
		t.Fatal(err)
	}
	vm, err := NewVM(bc)
	if err != nil {
		t.Fatal(err)
	}
	if err = vm.Run(); err != nil {
		t.Fatal(err)
	}
	vm.CollectGarbage()
	for name, want := range map[string]int64{"first": 1, "second": 2, "third": 81, "total": 2} {
		got, ok := vm.lookup(vm.globals, name)
		if !ok || got.Tag != ValueInt || got.I != want {
			t.Fatalf("%s = %#v, want %d", name, got, want)
		}
	}
	if len(vm.tasks) != 0 {
		t.Fatal("joined tasks were not released")
	}
	if _, err = vm.call("join", []TJValue{IntValue(1)}, Pos{1, 1}); err == nil {
		t.Fatal("stale handle accepted")
	}
}

func TestVMChannelsAndMutexes(t *testing.T) {
	src := `import "native/concurrency"
fn send(ch: int) -> int:
    let payload = []int{7, 8, 9}
    channelSend(ch, payload)
    channelSend(ch, 42)
    return 1
fn receive(ch: int) -> int:
    return channelReceiveInt(ch)
fn count(handles: []int) -> int:
    var i = 0
    while i < 30:
        mutexLock(handles[0])
        atomicAdd(handles[1], 1)
        taskYield()
        mutexUnlock(handles[0])
        i += 1
    return i
let m = mutexCreate()
let a = atomicInt(0)
let handles = []int{m, a}
let t1 = spawn(count, handles)
let t2 = spawn(count, handles)
let buffered = channelCreate(1)
let sender = spawn(send, buffered)
let message = channelReceive(buffered)
let second = channelReceiveInt(buffered)
let j = join(sender)
channelClose(buffered)
channelDestroy(buffered)
let direct = channelCreate(0)
let receiver = spawn(receive, direct)
channelSend(direct, 81)
let received = join(receiver)
channelClose(direct)
channelDestroy(direct)
let joined = join(t1) + join(t2)
let sum = atomicLoad(a)
atomicDestroy(a)
mutexDestroy(m)
`
	tokens, e := Lex(src)
	if e != nil {
		t.Fatal(e)
	}
	p, e := Parse(tokens)
	if e != nil {
		t.Fatal(e)
	}
	if e = Check(p); e != nil {
		t.Fatal(e)
	}
	bc, e := Compile(p)
	if e != nil {
		t.Fatal(e)
	}
	v, e := NewVM(bc)
	if e != nil {
		t.Fatal(e)
	}
	v.memory.threshold = 1
	if e = v.Run(); e != nil {
		t.Fatal(e)
	}
	v.CollectGarbage()
	for name, want := range map[string]int64{"second": 42, "received": 81, "j": 1, "joined": 60, "sum": 60} {
		got, ok := v.lookup(v.globals, name)
		if !ok || got.Tag != ValueInt || got.I != want {
			t.Fatalf("%s=%v want %d", name, got, want)
		}
	}
	got, ok := v.lookup(v.globals, "message")
	if !ok || v.memory.Format(got) != "[7, 8, 9]" {
		t.Fatalf("managed channel message lost: %v", got)
	}
	if len(v.syncObjects) != 0 {
		t.Fatal("sync handles leaked")
	}
}
