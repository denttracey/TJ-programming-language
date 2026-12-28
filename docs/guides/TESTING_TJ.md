# TJ testing and benchmark layout

Run these commands from the repository root after building both compilers.

| Check | Entry point |
| --- | --- |
| Repository integrity, Go tests, numeric keys, YAML, ABI and local HTTP authority | `sh test.sh fast` |
| Compiler architecture, native math, web, desktop and networking | `sh test.sh full` |
| Extended sanitizers, GC qualification and performance scoreboard | `sh test.sh nightly` |
| Evidence-producing source and compiler qualification | `bash scripts/test/qualify-consolidated.sh` |
| Native GUI drawing, lifecycle, events and optional linking | `sh scripts/test/test-native-gui.sh ./tjc ./tjc-stage2-rebuilt` |
| Desktop backend compile checks | `python3 tests/native_gui_backends.py` |
| Native Torrent downloads, cancellation and relocated packages | `sh scripts/test/test-native-torrent-gui.sh ./tjc ./tjc-stage2-rebuilt` |
| SQLite and Redis qualification | [Database guide](DATABASES_TJ.md) |

`tests/` contains integration drivers and inputs shared across the Go seed
compiler, rebuilt compiler, VM and C runtime. Some tests take a compiled
example as input. Network and GC runners refer to fixture stems and append
the extension at runtime. Tests that need a network listener, display,
failure mode or compiler option can still be run independently. A few profile
helpers live with the verification scripts that import them. The
qualifiers supply their environment and test arguments.

`tests/qualification/` holds Go checks against package APIs and repository
artifacts. Other Go tests access package-private compiler state, interpreter
objects, or verification helpers from `internal/tj`. Keeping them in the
owning package preserves access without exposing test hooks as production API.
Both sets run with `go test ./...`.

`bench/` holds standalone benchmarks, workload sources, and sampling scripts. For
example, run the desktop update benchmark with:

```sh
python3 bench/native_gui_bench.py --updates 1000 --repetitions 3 ./tjc ./tjc-stage2-rebuilt
```

The benchmark verifies its stateful work and reports runtime and sampled
memory. Use the [benchmark guide](../benchmarks/BENCHMARKS.md) for comparable
measurements across revisions.

The C formatting gate covers the amalgamated runtime and its source
fragments. The platform bridge has its own translation units, so format
`runtime/gui/` directly with the same repository style. Go uses `gofmt`.
