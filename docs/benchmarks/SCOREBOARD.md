# Native TJ versus Clang -O2 scoreboard

Run `python3 tests/native_scoreboard.py ./tjc-stage2-rebuilt --report-json verification/scoreboard.json` (create `verification/` first). The native TJ compiler builds with `-O2`; Clang builds equivalent C fixtures with `-O2`. One warmup and three alternating measured trials per workload by default. Raw measurements, checksums, platform, compiler hash and source hashes are in JSON. Benchmark on an otherwise idle machine with fixed configuration; compare within the same platform.

| Workload | Clang 17 Linux | TJ self-hosted Linux | C/TJ performance ratio |
|---|---:|---:|---:|
| Typed scalar loop (3,000,000 iterations) | 7.745 ms | 13.557 ms | 1.750x |
| Allocation churn (200,000 objects; retain 256) | 2.816 ms | 344.718 ms | 122.413x |
| Loopback HTTP (16 clients, 25 requests, 8 waves) | 21,899 req/s | 8,416 req/s | 2.602x |

Initial local comparison, three trials, self-hosted Stage 1 development compiler. Scalar checksum 497713852518; allocation checksum 80001000000; every one of 3200 HTTP responses per trial verified. The scalar and churn measurements include process startup. The C churn fixture manually frees evicted objects, whereas TJ uses its managed heap; this is an application-work comparison, not equivalent GC implementations. The C HTTP fixture handles only the fixed benchmark request shape, using a bounded pthread server; TJ uses its general web parser/router with pthread scheduling. This is not a comparison of production HTTP feature parity, internet throughput or security. Client work is shared by both server benchmarks. No performance target is a correctness waiver.

For future revisions preserve the workloads, verification and configuration. Report all three numbers even if a workload regresses. Investigate churn first rather than adding speculative optimization switches.

## R55 comparison on Linux x86-64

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

### Native library fixtures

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

### Small archive creation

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

## R56 comparison on Linux x86-64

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
or runtime speedup. The [R56 self-compile measurements](../releases/R56.md#linux-self-compile-measurements)
measure the compiler itself.
