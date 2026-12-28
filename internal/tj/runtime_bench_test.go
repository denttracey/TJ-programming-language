package tj

import (
	"fmt"
	"strconv"
	"testing"
)

const benchmarkArenaBatch = 2048

// BenchmarkTJValueArithmetic isolates the tagged-value arithmetic dispatch.
func BenchmarkTJValueArithmetic(b *testing.B) {
	a, c := IntValue(123456), IntValue(789)
	var sink TJValue
	b.ReportAllocs()
	b.ResetTimer()
	for i := 0; i < b.N; i++ {
		var err error
		sink, err = applyTJBinary("+", a, c, nil)
		if err != nil {
			b.Fatal(err)
		}
	}
	benchmarkValueSink = sink
}

var benchmarkValueSink TJValue

// BenchmarkTJMemoryAllocate measures arena object creation without collection.
func BenchmarkTJMemoryAllocate(b *testing.B) {
	b.ReportAllocs()
	for i := 0; i < b.N; i++ {
		m := NewTJMemory()
		for j := 0; j < benchmarkArenaBatch; j++ {
			m.NewArray([]TJValue{IntValue(int64(j))})
		}
	}
	b.ReportMetric(float64(benchmarkArenaBatch), "objects/op")
}

// BenchmarkTJMemoryAllocateAndCollect exercises the adaptive collection path.
// One in every 128 allocations is retained; all other objects should be swept.
func BenchmarkTJMemoryAllocateAndCollect(b *testing.B) {
	var totalCollections, totalReclaimed uint64
	b.ReportAllocs()
	for i := 0; i < b.N; i++ {
		m := NewTJMemory()
		roots := make([]TJValue, 0, benchmarkArenaBatch/128)
		for j := 0; j < benchmarkArenaBatch; j++ {
			v := m.NewArray([]TJValue{IntValue(int64(j))})
			if j%128 == 0 {
				roots = append(roots, v)
			}
			m.MaybeCollect(roots)
		}
		m.Collect(roots)
		_, _, collections, reclaimed, _ := m.Stats()
		totalCollections += collections
		totalReclaimed += reclaimed
	}
	b.ReportMetric(float64(totalCollections)/float64(b.N), "collections/op")
	b.ReportMetric(float64(totalReclaimed)/float64(b.N), "reclaimed/op")
	b.ReportMetric(float64(benchmarkArenaBatch), "objects/op")
}

// BenchmarkTJMemoryCollectLiveCycle times tracing a fully reachable cyclic
// graph. Construction is included so each iteration has a fresh independent
// graph and the benchmark is reproducible without hidden setup state.
func BenchmarkTJMemoryCollectLiveCycle(b *testing.B) {
	const nodes = 1024
	b.ReportAllocs()
	for i := 0; i < b.N; i++ {
		m := NewTJMemory()
		values := make([]TJValue, nodes)
		for j := range values {
			values[j] = m.NewArray(nil)
		}
		for j := range values {
			o, _ := m.Object(values[j])
			o.Array = append(o.Array, values[(j+1)%nodes])
		}
		m.Collect([]TJValue{values[0]})
	}
	b.ReportMetric(float64(nodes), "cycle-nodes/op")
}

// BenchmarkTJMemoryRetention reports the retained set and sweep volume after
// a deterministic churn workload. The retained objects form the live roots.
func BenchmarkTJMemoryRetention(b *testing.B) {
	var liveTotal, reclaimedTotal uint64
	b.ReportAllocs()
	for i := 0; i < b.N; i++ {
		m := NewTJMemory()
		roots := make([]TJValue, 0, benchmarkArenaBatch/64)
		for j := 0; j < benchmarkArenaBatch; j++ {
			v := m.NewArray([]TJValue{IntValue(int64(j))})
			if j%64 == 0 {
				roots = append(roots, v)
			}
		}
		m.Collect(roots)
		live, _, _, reclaimed, _ := m.Stats()
		liveTotal += uint64(live)
		reclaimedTotal += reclaimed
	}
	b.ReportMetric(float64(liveTotal)/float64(b.N), "live-objects/op")
	b.ReportMetric(float64(reclaimedTotal)/float64(b.N), "reclaimed/op")
}

func BenchmarkTJStringInternHit(b *testing.B) {
	m := NewTJMemory()
	m.Intern("a-stable-interned-string")
	var sink uint32
	b.ReportAllocs()
	b.ResetTimer()
	for i := 0; i < b.N; i++ {
		sink = m.Intern("a-stable-interned-string")
	}
	benchmarkStringSink = sink
}

func BenchmarkTJStringInternMiss(b *testing.B) {
	m := NewTJMemory()
	b.ReportAllocs()
	for i := 0; i < b.N; i++ {
		m.Intern("unique-string-" + strconv.Itoa(i))
	}
	_, _, _, _, count := m.Stats()
	b.ReportMetric(float64(count), "interned-strings")
}

var benchmarkStringSink uint32

func benchmarkProgram(b *testing.B, src string) *Bytecode {
	b.Helper()
	tokens, err := Lex(src)
	if err != nil {
		b.Fatal(err)
	}
	program, err := Parse(tokens)
	if err != nil {
		b.Fatal(err)
	}
	bc, err := Compile(program)
	if err != nil {
		b.Fatal(err)
	}
	return bc
}

// BenchmarkTJVMExecution compiles once, then measures VM construction and
// execution for a small arithmetic/collection-heavy TJ program.
func BenchmarkTJVMExecution(b *testing.B) {
	bc := benchmarkProgram(b, `fn main():
    var total = 0
    for i := 0; i < 100; i++:
        let values = [i, i + 1, i + 2]
        total += values[0]
`)
	var collections, reclaimed uint64
	b.ReportAllocs()
	b.ResetTimer()
	for i := 0; i < b.N; i++ {
		vm, err := NewVM(bc)
		if err != nil {
			b.Fatal(err)
		}
		if err = vm.Run(); err != nil {
			b.Fatal(err)
		}
		_, _, c, r := vm.HeapStats()
		collections += c
		reclaimed += r
	}
	b.ReportMetric(float64(collections)/float64(b.N), "collections/op")
	b.ReportMetric(float64(reclaimed)/float64(b.N), "reclaimed/op")
	b.ReportMetric(100, "loop-iterations/op")
}

// BenchmarkTJVMExecutionWithGC makes the collector work visible in the VM
// benchmark by allocating a short-lived array on every loop iteration.
func BenchmarkTJVMExecutionWithGC(b *testing.B) {
	bc := benchmarkProgram(b, `fn main():
    var total = 0
    for i := 0; i < 1000; i++:
        let values = [i, i + 1]
        total += values[0]
`)
	var collections, reclaimed uint64
	b.ReportAllocs()
	b.ResetTimer()
	for i := 0; i < b.N; i++ {
		vm, err := NewVM(bc)
		if err != nil {
			b.Fatal(err)
		}
		if err = vm.Run(); err != nil {
			b.Fatal(err)
		}
		_, _, c, r := vm.HeapStats()
		collections += c
		reclaimed += r
	}
	b.ReportMetric(float64(collections)/float64(b.N), "collections/op")
	b.ReportMetric(float64(reclaimed)/float64(b.N), "reclaimed/op")
	b.ReportMetric(1000, "loop-iterations/op")
}

// BenchmarkTJMemoryStatsSmoke is intentionally small and verifies that the
// benchmark package's metrics remain stable and meaningful.
func BenchmarkTJMemoryStatsSmoke(b *testing.B) {
	for i := 0; i < b.N; i++ {
		m := NewTJMemory()
		m.NewArray([]TJValue{IntValue(int64(i))})
		objects, allocations, _, _, strings := m.Stats()
		if objects != 1 || allocations != 1 || strings != 1 {
			b.Fatal(fmt.Sprintf("unexpected stats: objects=%d allocations=%d strings=%d", objects, allocations, strings))
		}
	}
}
