# TJ — Phase 6 R56.1 native compiler development preview

Latest development revision [Phase 6 R56.1 — automatic optimization preview](docs/README.md). See [CHANGELOG.md](CHANGELOG.md) for historical releases.

TJ is an indentation-sensitive, statically checked programming language that compiles through a verified LLVM IR backend to standalone native executables. The Go Stage 0 compiler and the TJ-written, self-hosted Stage 2 compiler share the independent native runtime. The frozen VM remains a differential test oracle. There is no Go or Python application runtime dependency in the resulting executable.

## Quick start

Install Go 1.22+, Clang/LLVM, libffi development headers and Python 3 for qualification. Native Linux/macOS builds are supported; optional native GUI programs have platform-specific development and display requirements.

```sh
go build -o tjc ./cmd/tjc
./tjc check examples/hello.tj
./tjc emit-ir examples/hello.tj -O3 -o hello.ll
./tjc build examples/hello.tj -O3 -o hello
./hello
./tjc run examples/factorial.tj
sh selfhost/bootstrap.sh -O3
```

The CLI supports check, tokens, emit-ir, build and run, with native optimization profiles -O0/-O1/-O2/-O3/-Os. Stage 0 also retains vm-run for the reference VM. The strict retained backend is required for normal native compilation. For full CLI, build dependencies and native recovery see [compiler](docs/COMPILER.md).

## Language

```tj
fn main():
    var total = 0
    for i in 0..5:
        if i == 0:
            println("start")
        elif i < 4:
            total += i
        else:
            println("last", i)
    println(total)
```

TJ supports typed functions, arrays/maps, classes/interfaces/traits, explicit generics and callable objects, canonical exhaustive enum match, multiline brace literals, half-open integer ranges and elif-only conditional chains. See the supported subsets, scoping, exceptions and limitations in [language specification](docs/LANGUAGE_SPEC.md). Unsupported features fail rather than silently falling back in strict builds.

## Documentation and qualification

- [Documentation index](docs/README.md)
- [Compiler architecture, CLI and bootstrap](docs/COMPILER.md)
- [Language specification](docs/LANGUAGE_SPEC.md)
- [Runtime, GC and synchronization](docs/RUNTIME.md)
- [Libraries, databases, networking, web and desktop](docs/LIBRARIES.md)
- [Tests, known issues and release gates](docs/TESTING.md)
- [Performance baselines](docs/BENCHMARKS.md)

```sh
go test ./...
sh test.sh fast
python3 tests/native_strict_coverage.py ./tjc ./tjc-stage2-rebuilt --expected-count 310
```

This source-only development checkpoint is not a fully qualified cross-platform release. Read the known issues and evidence requirements before interpreting full/nightly results. Build artifacts and evidence logs are not included in the source ZIP.
