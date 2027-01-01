# TJ benchmarks — revision-labelled evidence

These are historical measured baselines, not new benchmarks of the elif/7-docs source. Use the same machine, compiler/Clang/Go version, CPU admission, optimization level, collector and input, warm up, alternate paired trials, report verified checksums and raw evidence. Keep timing and profiling runs separate. Wall time from a shared host is noisy; compare all workloads including regressions. No benchmark waives correctness or release requirements.

## Go/VM tagged value benchmarks

```sh
go test ./internal/tj -run '^$' -bench '^BenchmarkTJ' -benchmem -benchtime=1s -count=5
./bench.sh
```

Record separate before/after runs and compare using benchstat when available. The tests include tagged arithmetic; 2048-object arena allocation/churn; tracing a 1024-node live cycle; 32-root retention; string intern hit/miss; VM execution and GC. Go B/op and allocs/op include host allocation overhead, not TJ managed-heap logical bytes. Intern misses retain entries for VM lifetime. Historical sample: 2026-11-22, Go 1.23.2 linux/amd64, Xeon Platinum 8370C @ 2.80GHz (3 visible CPUs), median of three 300ms trials; the workload revision predates R56 and is not directly comparable to native Stage 2.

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

### Native typed-lowering historical comparison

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

## Native TJ versus Clang -O2 scoreboard

Run `python3 tests/native_scoreboard.py ./tjc-stage2-rebuilt --report-json verification/scoreboard.json` (create `verification/` first). The native TJ compiler builds with `-O2`; Clang builds equivalent C fixtures with `-O2`. One warmup and three alternating measured trials per workload by default. Raw measurements, checksums, platform, compiler hash and source hashes are in JSON. Benchmark on an otherwise idle machine with fixed configuration; compare within the same platform.

| Workload | Clang 17 Linux | TJ self-hosted Linux | C/TJ performance ratio |
|---|---:|---:|---:|
| Typed scalar loop (3,000,000 iterations) | 7.745 ms | 13.557 ms | 1.750x |
| Allocation churn (200,000 objects; retain 256) | 2.816 ms | 344.718 ms | 122.413x |
| Loopback HTTP (16 clients, 25 requests, 8 waves) | 21,899 req/s | 8,416 req/s | 2.602x |

Initial local comparison, three trials, self-hosted Stage 1 development compiler. Scalar checksum 497713852518; allocation checksum 80001000000; every one of 3200 HTTP responses per trial verified. The scalar and churn measurements include process startup. The C churn fixture manually frees evicted objects, whereas TJ uses its managed heap; this is an application-work comparison, not equivalent GC implementations. The C HTTP fixture handles only the fixed benchmark request shape, using a bounded pthread server; TJ uses its general web parser/router with pthread scheduling. This is not a comparison of production HTTP feature parity, internet throughput or security. Client work is shared by both server benchmarks. No performance target is a correctness waiver.

For future revisions preserve the workloads, verification and configuration. Report all three numbers even if a workload regresses. Investigate churn first rather than adding speculative optimization switches.

### R55 comparison on Linux x86-64

Clang 19.1.7, Go Stage 0 and rebuilt TJ Stage 2, with the same three
fixtures and checksums. The table reports measured medians from each run.
These were shared-host measurements with variable C reference times, so
compare the TJ columns within each compiler and use the allocation counters
for a more stable measure of churn.

| Compiler | Workload | R54.2 C | R54.2 TJ | R55 C | R55 TJ |
|---|---|---:|---:|---:|---:|
| Stage 0 | Scalar | 10.713 ms | 22.649 ms | 24.022 ms | 19.120 ms |
| Stage 0 | Churn | 3.818 ms | 1114.625 ms | 5.234 ms | 439.592 ms |
| Stage 0 | HTTP | 6089.591 req/s | 3655.538 req/s | 6705.731 req/s | 2720.215 req/s |
| Stage 2 rebuilt | Scalar | 11.135 ms | 18.240 ms | 8.239 ms | 31.298 ms |
| Stage 2 rebuilt | Churn | 4.203 ms | 678.765 ms | 10.655 ms | 404.237 ms |
| Stage 2 rebuilt | HTTP | 6439.124 req/s | 4283.308 req/s | 5716.909 req/s | 3209.751 req/s |

The profiled Stage 0 churn run made 1,600,015 managed allocation requests
for 75,404,544 payload bytes in R54.2. R55 made 600,185 requests for
41,814,064 bytes, a reduction of 62.5% in requests and 44.5% in requested
payload bytes. The two baseline GC collections took 261 ms in the profiled
run, including 196 ms building the heap index. The updated single collection
took 75 ms, including 52 ms for its heap index. These timings include
profiling overhead. Churn still spent substantially more time than the C
reference and the HTTP measurements declined on both compilers.

#### Native library fixtures

Run `python3 bench/native_library_bench.py /path/to/r54.2/tjc ./tjc` to
reproduce. This tool builds each fixture at `-O3`, runs one warmup and five
alternating measurements with a generational collector, verifies the
fixture output and reports process wall time. The JSON fixture runs through
the MVT template and web stack. The regex and crypto case checks known
functional vectors. The gzip case verifies encoded data using Python.

| Workload | R54.2 median | R55 median |
|---|---:|---:|
| YAML | 90.51 ms | 70.42 ms |
| JSON and web templating | 20.25 ms | 7.74 ms |
| SQLite SQL workspace | 14.79 ms | 8.41 ms |
| Regex and crypto vectors | 306.50 ms | 345.49 ms |
| Gzip | 119.72 ms | 15.76 ms |

#### Small archive creation

Run `python3 bench/native_archive_small_bench.py /path/to/r54.2/tj-archive-gui ./tj-archive-gui`.
This benchmark uses 12 files, alternates five trials after one warmup and
checks each resulting archive through Python. Times include process startup,
creation and publication. Shared-host variance is visible across runs,
especially for bzip2.

| Format | R54.2 median | R55 median |
|---|---:|---:|
| ZIP | 84.16 ms | 11.42 ms |
| TAR | 12.00 ms | 8.61 ms |
| TAR + gzip | 169.39 ms | 33.47 ms |
| TAR + bzip2 | 489.72 ms | 287.65 ms |
| TAR + XZ | 148.86 ms | 39.37 ms |

### R56 comparison on Linux x86-64

The rebuilt Stage 2 compilers built the same fixtures at `-O2`, and every
trial passed its checksum or HTTP response check. These medians are from
three trials per workload on a shared host, with both processes pinned
to the same two logical CPUs.

| Workload | R55.2 Clang | R55.2 TJ | R56 Clang | R56 TJ |
|---|---:|---:|---:|---:|
| Typed scalar loop | 8.050 ms | 16.168 ms | 8.521 ms | 26.235 ms |
| Allocation churn | 4.431 ms | 147.388 ms | 4.332 ms | 129.716 ms |
| Loopback HTTP | 18,944 req/s | 8,973 req/s | 23,970 req/s | 9,576 req/s |

The scalar and churn fixtures emitted byte-identical LLVM IR across
revisions, so their timing differences do not demonstrate a code generation
or runtime speedup. The [R56 self-compile measurements](#linux-self-compile-measurements)
measure the compiler itself.

## Linux self-compile measurements

Both rebuilt compilers emitted LLVM IR for the same R55.2 compiler source
at `-O3` with the strict backend and native graph enabled. The emitted
LLVM IR matched byte for byte. Serial wall time and peak RSS are medians
of three interleaved runs on the same host. Allocation and lock counters
come from one profiled run per compiler at each worker setting. Run the
following from each release's source root, using the same absolute input
path. For the profiled runs, add `TJ_RUNTIME_PROFILE=1` and
`TJ_ALLOC_SITE_PROFILE=1`, and repeat with `TJ_COMPILER_WORKERS=4`.

```sh
TJ_COMPILER_R25_GRAPH=1 TJ_COMPILER_BACKEND=strict TJ_COMPILER_INTERNALS=1 \
  TJ_COMPILER_WORKERS=1 ./tjc-stage2-rebuilt emit-ir \
  /path/to/r55.2/selfhost/compiler_driver.tj -O3 -o /tmp/tj-self-compile.ll
```

| Metric | R55.2 | R56 |
|---|---:|---:|
| Serial wall time | 13.435 s | 13.215 s |
| Serial peak RSS | 123,964 KiB | 124,932 KiB |
| Serial managed allocation requests | 1,552,417 | 1,498,718 |
| Serial managed payload requested | 269,113,817 bytes | 265,664,278 bytes |
| Serial time inside GC, profiled | 1.288 s | 1.030 s |
| Four-worker runtime reader-gate acquisitions | 19,934,432 | 19,531,217 |
| Four-worker object-lock acquisitions | 20,892,424 | 20,489,209 |
| Four-worker time inside GC, profiled | 1.224 s | 1.077 s |

The serial median fell by 1.6% across these trials.
The runs overlap, so the size of the timing change remains uncertain.
The four-worker profiled run took 17.304 seconds on R55.2 and
17.329 seconds on R56. GC durations come from individual profiled
runs and vary with the host.

## R55.1 to R55.2 archive timing check (Linux)

The comparison used the same rebuilt compiler stage, Balanced compression
settings and archive inputs. The mixed-data fixture combines repeated text
with seeded random bytes. Python compared every archived file with its
source. Times include executable startup. The larger bzip2 fixture was
measured once per version on the shared host.

| Input and format | R55.1 create | R55.2 create | R55.1 browse | R55.2 browse |
|---|---:|---:|---:|---:|
| 1,200 small files, TAR | 0.161 s | 0.094 s | 0.277 s | 0.058 s |
| 192 KiB mixed, TAR.GZ | 0.197 s | 0.222 s | 0.650 s | 0.339 s |
| 192 KiB mixed, TAR.BZ2 | 2.530 s | 1.908 s | 1.404 s | 0.566 s |
| 192 KiB mixed, TAR.XZ | 0.589 s | 0.590 s | 0.650 s | 0.815 s |
| 1.37 MiB mixed, TAR.BZ2 | 29.576 s | 15.862 s | 12.173 s | 6.604 s |


## Range-loop allocation evidence (R56 range-loops checkpoint)

Go Stage 0 and rebuilt Stage 2, Clang 19.1.7 on the Linux workspace, strict -O3. The scalar-loop test reported 7 allocation requests and 408 requested payload bytes independent of 100000/200000/400000 iterations, in both GC modes, for each tested lexer configuration. Range-induced allocation delta: zero. These counters include program startup; they do not establish wall-clock speed.

The pre/post migration `unpackTokenArena` probe used the same 5009-token ASCII fixture and identical output. Both compilers emitted unboxed i64 counters; the saved bound moved outside the loop. The earlier checkpoint logged identical total requests (49047) and requested payload bytes (3733860) before/after, for both collectors and both compilers. Token/body allocations are included; no range-induced allocation increase was observed. The elif-only regression also reran the scalar allocation test; no new timing benchmark is claimed.

## Reproducing and recording

Use the native scoreboard and controlled compiler comparison with verified, identical sources and platform configuration. The current release thresholds are in [release policy](releases/RELEASE_POLICY.json); [testing](TESTING.md) distinguishes development preview from complete cross-platform evidence. Compare archive/library fixtures with the same input and output checks. Keep raw profiler outputs and executable hashes in verification artifacts; no benchmark output belongs in the source ZIP.


## R56.1 API-contracts allocation-sources preview (Linux observation)

Measured 2026-12-30 using the API-contracts source ZIP SHA-256
`8228dda37f9d47b19aa5ebf374aeec57b102dfe83f90852cc50295f3e6c67c65`
versus the targeted allocation-sources changes, Stage 0 strict `-O3`,
Go 1.24.4, Clang 19.1.7, Linux x86-64, shared host. These are exact runtime
counters from specific checksum-verified probes, not isolated wall-time
benchmarks or new qualification of the historical R56 numbers.

| Probe / metric | API-contracts baseline | Allocation-sources preview |
|---|---:|---:|
| Serial: 50,000 length reads + 50,000 one-element array constructions, managed requests | 150,006 | 100,006 |
| Serial requested payload bytes | 8,800,320 | 6,000,320 |
| Serial full collections (default threshold) | 1 | 0 |
| 4 pthread tasks x 20,000 shared array length reads, managed requests (each GC mode) | 80,012 | 12 |
| Parallel requested payload bytes (each GC mode) | 4,480,656 | 656 |
| Parallel heap-shard lock acquisitions, full | 1,310 | 6 |
| Parallel heap-shard lock acquisitions, generational | 1,307 | 6 |
| Parallel collections, full / generational | 62 / 63 | 0 / 0 |
| Parallel shared object read guards (each GC mode) | 80,000 | 80,000 |

The serial checksums are 150,000 and 1,249,975,000; parallel checksum is
320,000. Parallel runs used `TJ_ENABLE_FIBERS=0`, `TJ_GC_MIN_BYTES=65536`
and `TJ_GC_NURSERY_BYTES=65536`; both probes enabled runtime and allocation
site profiling. Heap-shard counts and collections may vary with scheduling.
No shared-container guard or collector policy was removed. The reduction
comes primarily from eliminating temporary length boxes. The first append
optimization concerns the boxed-empty fallback, not already typed-empty
constructors; it is separately verified by the focused runtime unit.

## R56.1 allocation-lifetimes preview (Linux observation)

Measured 2026-12-30 with Stage 0 strict `-O3`, Go 1.24.4 and Clang 19.1.7
on the shared Linux workspace. The comparison baseline is the
allocation-sources preview ZIP SHA-256
`8ca4d8c49ec11bab97451a474e2dbe0412317dc47f0fd4fe7ebb9a9a038c0883`.
In a 20,000-iteration mixed bytearray-length/append/consume,
integer-map-membership/default and reference-index/length loop, both
versions produced the checksum 150,000. GC thresholds were
`TJ_GC_MIN_BYTES=4096` and `TJ_GC_NURSERY_BYTES=4096`, with
`TJ_RUNTIME_PROFILE=1` and `TJ_REQUIRE_GC=1`.

| Counter | Allocation-sources baseline | Allocation-lifetimes preview |
|---|---:|---:|
| Managed requests (both GC modes) | 140,021 | 20 |
| Requested payload bytes (both GC modes) | 7,841,113 | 1,113 |
| GC collection calls, full / generational | 2,641 / 1,892 | 0 / 0 |
| Reader gate acquisitions, 1,000 private bytearray writes from immutable bytes | 1,000 | 0 |
| Reader gate acquisitions, 1,000 published bytearray writes from immutable bytes | 1,000 | 1,000 |

The last two rows use a separate C runtime probe in parallel mode. These
are scoped counters, not isolated timing measurements or qualification of
the historical R56 benchmark. Direct map indexing, insertion and dynamic
or retaining operations may still require boxes. The collector policy,
publication barrier and shared destination synchronization are unchanged.

## R56.1 Phase 2 crypto preview (Linux observation)

Measured 2026-12-31 on the shared Linux x86-64 workspace (kernel 6.18.64,
Clang 19.1.7); both library versions were built with the same rebuilt
Phase 1D Stage 2 compiler (SHA-256
`592fe90f3db9944f37c98edc9a2c742b645e955a74e86414876d566e5c02e340`).
The baseline is the Phase 1D library before the Phase 2 crypto rewrite.
One process hashes a 16 KiB input four times (MD5/SHA-256), or seals it
once (AES-128-GCM, empty AAD). Every before/after output matched. With
generational GC and `TJ_REQUIRE_GC=1`, timings are medians of seven
alternating paired runs without profiling; counts are from a separate
profiled run per variant.

| Workload | Before median (ms) | After median (ms) | Managed requests before / after | Requested payload bytes before / after |
|---|---:|---:|---:|---:|
| MD5 x4 | 151.971 | 34.854 | 1,644,971 / 329,087 | 92,403,782 / 18,708,834 |
| SHA-256 x4 | 1020.769 | 48.651 | 7,697,900 / 329,160 | 431,108,114 / 18,452,966 |
| AES-128-GCM x1 | 1342.672 | 573.801 | 91,359 / 87,259 | 4,880,117 / 4,699,717 |

Host isolation is not established; these measurements are scoped
development observations, not isolated release qualification or C
performance comparisons. No historical baseline was relabeled. Digest
schedules still use managed signed arrays, since fixed-width aggregate
storage is outside this phase. These results are not a cryptographic
side-channel audit.

## R56.1 Phase 3 temporary-allocation preview (Linux observation)

Measured 2026-12-31 on the same shared Linux x86-64 workspace (kernel
6.18.64, Clang 19.1.7). Both versions use the identical Phase 2 library and
runtime, strict `-O3`, generational GC and `TJ_REQUIRE_GC=1`. The only
compiler change is Phase 3: the Phase 2 Stage 2 executable SHA-256
`592fe90f3db9944f37c98edc9a2c742b645e955a74e86414876d566e5c02e340`
versus Phase 3 Stage 2 (identical to its rebuild)
`26425c1cc64a7777958b6e6dfecc139a3637ef9eba4add43fb3d05839c331290`.
Timings are medians of seven alternating paired unprofiled runs; managed
allocation and collection counts are from a separate profiled run per
variant. All outputs matched. The synthetic workload performs 100,000
iterations of byte indexing and a small private scalar-array helper.
The crypto workload uses a 16 KiB input, with the same repetition counts
as the preceding Phase 2 measurement.

| Workload | Before median (ms) | After median (ms) | Managed requests before / after | Requested payload bytes before / after | GC collection calls before / after |
|---|---:|---:|---:|---:|---:|
| Synthetic temporary churn | 124.687 | 22.384 | 300,009 / 9 | 13,600,460 / 460 | 6 / 0 |
| MD5 x4 | 60.619 | 18.536 | 329,087 / 119 | 18,708,833 / 286,337 | 8 / 0 |
| SHA-256 x4 | 76.779 | 32.169 | 329,160 / 200 | 18,452,965 / 31,205 | 8 / 0 |
| AES-128-GCM x1 | 496.877 | 495.246 | 87,259 / 21,627 | 4,699,716 / 1,024,324 | 2 / 0 |

These are shared-host development observations, not isolated release
qualification or comparisons against C. AES-GCM does not show a clear
timing improvement. Its runtime writer-wait call count remains 6,217;
the MD5 and SHA-256 counts also remain unchanged. The synthetic helper
retains conservative GC polls, including additional emitted sites for
fallible stack bounds checks (six before versus twelve after in Stage 2).
No collector or safepoint policy change, poll-free claim for that helper,
or new cryptographic security qualification is made.

## R56.1 Phase 4A/4B aggregate-temporary preview (Linux observation)

Measured 2026-12-31 on the shared Linux x86-64 workspace with Clang 19.1.7.
The Phase 3 Stage 2 executable SHA-256
`26425c1cc64a7777958b6e6dfecc139a3637ef9eba4add43fb3d05839c331290`
is compared to Phase 4A/4B (identical Stage 2 and rebuild)
`36965c41eafcd8a6995844b28796dd21ca24600f755fc457a47295d9528b466c`.
Both runtime copies have SHA-256
`ecd5162503e3997574b097b695bcc5f4c7e14f9a087afa8ef491d001f50e66cd`.
The unchanged `bench/scoreboard/churn.tj` workload constructs 200,000
records, retains 256, and produced checksum 80001000000 in every run.
`native_churn_revision.py` crossed both compiler binaries with both
byte-identical runtime copies at strict `-O2`; the installed GNU Time
binary in the toolchain was used in place of the absent `/usr/bin/time`.
The current-runtime cells below use seven trials for timing and RSS and a
separate profiling run for counters.

| Collector | Before median (ms) | After median (ms) | Managed requests before / after | Requested bytes before / after | GC collections before / after |
|---|---:|---:|---:|---:|---:|
| Full | 267.448 | 91.295 | 600,012 / 200,012 | 41,804,376 / 25,804,376 | 5 / 3 |
| Generational | 199.727 | 77.648 | 600,012 / 200,012 | 41,804,376 / 25,804,376 | 1 / 0 |

The old two scalar field boxes per construction are removed. Reference
array replacement still allocates each new managed record; Phase 4C is
required to attempt further safe elimination. These shared/contended
host timings are not isolated release measurements or a C comparison.

A separate strict `-O3` fixture creates two immutable scalar records
and a private read-only array for each helper invocation, and separately
constructs and mutates one private scalar record per loop iteration.
All outputs match, and both collectors report the same requested
allocation counts. The Phase 3 typed-only column enables its existing
scalar constructor/field switches, isolating the 4B proof from the 4A
default change:

| Iterations per loop | Phase 3 default requests | Phase 3 typed-only requests | With Phase 4A/4B |
|---|---:|---:|---:|
| 100 | 1,411 | 409 | 9 |
| 10,100 | 141,411 | 40,409 | 9 |

The new eligible workload requests 457 total managed payload bytes at
both sizes; no managed allocations are added per steady-state iteration.
This is not zero allocation for arbitrary structs or the original
replacement churn benchmark. Bounds checks, error edges and conservative
polls remain; no safepoint-policy or general lock-elision claim is made.


## R56.1 Phase 4C private replacement preview (Linux observation)

The existing `bench/scoreboard/churn.tj` workload (unchanged, `-O2`)
now permits growable private-record reuse. The 256-element initial ring
is still managed and rooted, but when 200,000 records are processed no
new managed record is needed for each replacement. In a Stage 0
counter-only run with either collector, 256 and 200,000 iterations both
requested exactly 268 managed allocations and 37,400 payload bytes.
Checksums were 132352 and 80001000000 respectively. Both bounds checking
and original reference semantics remain (see the escape fallbacks in
[compiler](COMPILER.md)). This does not imply zero startup allocations
or general inline storage for escaping reference arrays.

At `-O3`, the private fixed plus growable mixed-field fixture in
`tests/native_private_replacement.py` requested 10 allocations and 862
bytes total for either 100 or 10,100 iterations; the growable-only
`-O2` fixture requested nine allocations and 806 bytes at either size.
No isolated release or full platform timing claims are made.

The same workload was measured by the rebuilt-compiler benchmark harness
on Linux x86-64 (kernel 6.18.64, glibc 2.41) using the Phase 4A/4B Stage 2
(`36965c41eafc`) and Phase 4C Stage 2 (`8942a2d61d87`), seven trials per
compiler/runtime/collector cell. Both runtime copies have SHA-256
`ecd5162503e3997574b097b695bcc5f4c7e14f9a087afa8ef491d001f50e66cd`.
All four binaries returned checksum 80001000000. Counts are measured in
separate profiled runs. For the current-runtime cells:

| Collector | 4A/4B median ms | 4C median ms | 4A/4B requests | 4C requests | 4A/4B payload bytes | 4C payload bytes | 4A/4B collections | 4C collections |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Full | 72.668 | 61.517 | 200,012 | 268 | 25,804,376 | 37,400 | 3 | 0 |
| Generational | 177.030 | 92.711 | 200,012 | 268 | 25,804,376 | 37,400 | 0 | 0 |

Peak RSS medians for those cells were 15,335,424 to 1,179,648 bytes (full)
and 42,729,472 to 1,179,648 bytes (generational). Other tests/builds were
running on the shared host. Even the two identical-runtime cells differed
in timing, so these noisy medians illustrate the same-run development
comparison, not the isolated seven-trial release gate. They must not be
compared as isolated measurements against the historical R56/R56.1 rows.


## R56.1 Phase 4D temporary lifetimes preview (Linux observation)

These are counter-only comparisons on the shared Linux development host,
using the Phase 4C Stage 0 compiler from the previous source checkpoint
(SHA-256 of that ZIP:
`3399acda6ec070aa01dfc697792846b7664f69996bf64194fc6ac177614e0d7b`)
and Phase 4D Stage 0. Both use strict -O3 and the unchanged runtime
(SHA-256 `ecd5162503e3997574b097b695bcc5f4c7e14f9a087afa8ef491d001f50e66cd`).
The new fixture in `tests/native_temporary_lifetimes.py` constructs a
private mixed record per loop iteration, with an unobserved managed
field and a native integer field. Both collectors were exercised with
`TJ_GC_STRESS_EVERY=1`; outputs match.

| Iterations | 4C managed requests | 4D managed requests | 4C requested payload (B) | 4D requested payload (B) |
|---:|---:|---:|---:|---:|
| 100 | 108 | 8 | 13,904 | 404 |
| 10,100 | 10,108 | 8 | 1,363,904 | 404 |

The Phase 4D workload allocates nothing in its eligible steady-state
loop. The separate dead-branch fixture, with cross-block proof disabled
versus default, measures peak managed payload of 4,194,607 versus
3,145,840 bytes under forced full GC (approximately 25% lower),
and 4,194,775 versus 4,194,640 under forced generational GC. Allocation
counts and requested bytes are identical between the two lifetime modes.
Neither comparison establishes a general execution-time improvement,
host-isolated performance, C parity, or new release benchmark baselines.

## Phase 6 MVT shared-host development comparison

Linux x86-64, Clang 19.1.7, Go 1.24.4 Stage 0, strict `-O3`, generational GC,
32 MiB nursery and one GC worker. The identical fixture renders a 64-row
model 50 times, interpolating repeated text, number and boolean fields while
leaving a nested member unused. Seven alternating wall-clock trials; profiling
is separate. Each executable produced identical reference HTML and total byte
count. Source revisions: Phase 5 native-buffers preview and Phase 6 MVT/FFI preview.

| Metric | Phase 5 | Phase 6 |
|---|---:|---:|
| Managed allocation requests | 632,193 | 388,852 |
| Requested payload bytes | 45,245,545 | 31,950,393 |
| Wall time, median (shared host) | 451.861 ms | 278.085 ms |

Run `python3 bench/native_mvt_revision.py /path/to/phase5/tjc ./tjc --json /tmp/mvt.json`.
This host was not isolated; timings are noisy and are not a release benchmark.
Allocation counts are deterministic for this fixture and are not a guarantee
for every template or model. Historical R56 measurements above are unchanged.


## Phase 5 automatic specialization on the Phase 6 baseline

Seven unisolated Linux subprocess trials of identical 100,000-iteration
sources with the Phase 6 MVT/FFI preview compiler versus this follow-up,
strict Stage 0 `-O3`, shared host (contended by qualification builds).
These medians include process startup and are **not** isolated release
performance results. Allocation requests are from separate profiled runs.

| Workload | Baseline median (ms) | New median (ms) | Baseline requests | New requests |
|---|---:|---:|---:|---:|
| slice append | 136.45 | 10.08 | 300,009 | 9 |
| string concat3 | 56.29 | 29.24 | 200,007 | 100,007 |
| bytes concat3 | 70.46 | 54.01 | 200,013 | 100,013 |
| slice decode | 257.81 | 21.11 | 400,006 | 100,006 |


Run `python3 bench/native_automatic_buffer_bench.py /path/to/old/tjc /path/to/old/tj-src ./tjc --json /tmp/automatic-buffers.json`.
These measurements do not replace historical R56, Phase 5 or Phase 6
results. No SQLite, allocation-churn, SHA-256 or MVT speed target is
asserted by this microbenchmark.
