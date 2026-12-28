# TJValue runtime benchmarks

This directory contains reproducible Go benchmarks for the tagged TJ runtime.

## Run

From the repository root:

```sh
go test ./...
go test ./internal/tj -run '^$' -bench '^BenchmarkTJ' -benchmem -benchtime=1s -count=5
```

Or run `./bench.sh`. For comparisons between revisions, use the same Go version,
CPU power mode, machine, and command. Avoid running other CPU- or memory-heavy
workloads concurrently. `benchstat` can be used to compare saved outputs:

```sh
go test ./internal/tj -run '^$' -bench '^BenchmarkTJ' -benchmem -benchtime=1s -count=5 > before.txt
# make the code change
 go test ./internal/tj -run '^$' -bench '^BenchmarkTJ' -benchmem -benchtime=1s -count=5 > after.txt
benchstat before.txt after.txt
```

## What is measured

- `BenchmarkTJValueArithmetic`: tagged integer arithmetic dispatch.
- `BenchmarkTJMemoryAllocate`: arena object allocation without collection.
- `BenchmarkTJMemoryAllocateAndCollect`: 2,048 allocations per operation,
  retaining one object per 128 allocations; reports collection frequency and
  reclaimed objects.
- `BenchmarkTJMemoryCollectLiveCycle`: traces a 1,024-node reachable cycle.
- `BenchmarkTJMemoryRetention`: churns 2,048 objects, keeps 32 roots, then
  reports retained and reclaimed TJ objects.
- `BenchmarkTJStringInternHit` / `BenchmarkTJStringInternMiss`: existing-string
  lookup versus insertion of unique strings.
- `BenchmarkTJVMExecution`: executes a 100-iteration arithmetic/array program.
- `BenchmarkTJVMExecutionWithGC`: executes a 1,000-iteration program that
  allocates transient arrays and reports collections and reclaimed objects.

`B/op` and `allocs/op` are Go runtime allocation statistics, not a byte-exact
measurement of TJ logical heap occupancy. The `live-objects/op` and
`reclaimed/op` metrics report the TJ arena's logical object counts. The current
string interner is process/VM-lifetime storage and does not sweep interned
strings, so workloads that generate unbounded unique strings retain those
string entries; the miss benchmark makes that growth visible.

## Sample run (environment-specific)

The table reports the median of three runs collected on 2026-11-22 using Go
1.23.2, linux/amd64, on an Intel Xeon Platinum 8370C @ 2.80 GHz (3 CPUs
visible to the process), with `-benchtime=300ms -count=3`. These are a baseline
sample, not portable performance guarantees. Use the repeated 1-second command
above for serious comparisons.

| Benchmark | ns/op | B/op | allocs/op | Additional TJ metric |
|---|---:|---:|---:|---|
| TJValue arithmetic | 10.73 | 0 | 0 | — |
| Arena allocate (2,048 objects) | 477,766 | 597,102 | 4,156 | 2,048 objects/op |
| Allocate + adaptive GC (2,048 objects) | 431,774 | 441,296 | 4,133 | 16 collections/op; 2,032 reclaimed/op |
| Trace live 1,024-node cycle | 424,640 | 351,790 | 2,154 | 1,024 cycle nodes/op |
| Retention after churn | 538,278 | 598,460 | 4,163 | 32 live; 2,016 reclaimed/op |
| String interner hit | 4.729 | 0 | 0 | — |
| String interner miss | 647.8 | 224 | 2 | 1,000,001 interned strings in this run |
| VM execution (100 loop iterations) | 709,982 | 1,433,511 | 2,844 | 2 collections/op; 258 reclaimed/op |
| VM execution + GC (1,000 iterations) | 6,159,062 | 12,120,043 | 25,056 | 22 collections/op; 2,958 reclaimed/op |

## Reading the sample

- The 2,048-object churn benchmark retained 32 objects (1.56%) and reclaimed
  2,016 (98.44%) after its explicit collection.
- The VM stress workload averaged about 45.5 loop iterations per collection
  (1,000 iterations / 22 collections) in this sample.
- The intern-hit path was allocation-free in this run. Intern misses allocate
  and permanently grow the current interner; this is an intentional current
  limitation, not evidence that string storage is garbage-collected.
- The benchmark includes Go map/slice/object overhead. It measures this
  implementation, not a comparison against another language runtime or an
  earlier TJ runtime revision.

For CPU and allocation profiles:

```sh
go test ./internal/tj -run '^$' -bench BenchmarkTJVMExecutionWithGC -cpuprofile cpu.out -memprofile mem.out
go tool pprof cpu.out
go tool pprof -alloc_space mem.out
```

## Native typed-lowering comparison

Run `./bench/native_types.sh` to compile the same one-million-iteration integer
loop twice: once with `TJ_DISABLE_NATIVE_TYPES=1` (boxed baseline) and once
with native typed lowering enabled. The script checks that both executables
produce identical output, reports executable sizes, warms each executable,
and reports the median of seven wall-clock process runs.

A sample run collected on 2026-11-23 with Go 1.23.2, Clang 17.0.0,
linux/amd64 (3 CPUs visible to the process) produced:

| Build | Executable bytes | Median wall time |
|---|---:|---:|
| Boxed ABI | 21,328 | 0.113482 s |
| Typed ABI | 21,120 | 0.027779 s |

Both produced `499999500000`; this sample measured a 4.09x speedup and a
208-byte smaller executable with typed lowering. It is a small synthetic loop,
not a general TJ application benchmark. The result includes process startup and
runtime allocation costs, and should be remeasured on the target machine.
