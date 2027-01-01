# TJ documentation — Phase 6 R56.1 development preview (MVT, native services and automatic optimization)

TJ is an indentation-sensitive, statically checked language that emits LLVM IR and links standalone native executables. Both Go Stage 0 and the TJ-written Stage 2 compiler remain supported; the frozen Go VM is a differential test oracle. This source checkpoint is a development preview, not a cross-platform release certificate.

## Getting started

Install Go 1.22 or later, Clang/LLVM, libffi development headers, and Python 3 for qualification. Native builds target Linux and macOS; GUI apps have additional platform prerequisites.

```sh
go build -o tjc ./cmd/tjc
./tjc run examples/hello.tj
sh selfhost/bootstrap.sh -O3
```

## Authoritative references

| Document | Scope |
|---|---|
| [Language specification](LANGUAGE_SPEC.md) | Types, syntax, scoping, canonical enum match, multiline literals, integer ranges, elif-only chains, supported and unsupported forms |
| [Compiler](COMPILER.md) | CLI, build and bootstrap, installation, compiler organization, settings, maintainability and remaining migration |
| [Runtime](RUNTIME.md) | Native GC, scheduling, synchronization, ownership and lifetime contracts |
| [Libraries](LIBRARIES.md) | Current module APIs, formats, databases, networking, web and native desktop |
| [Testing](TESTING.md) | Reproducibility, qualification tiers, source integrity, known failures and release policy |
| [Benchmarks](BENCHMARKS.md) | Reproduction commands and revision-specific measured baselines |

Use the language specification for semantics, not historical notes. Implementation and tests decide disagreements with older descriptions. Historical milestones are recorded in the root [changelog](../CHANGELOG.md); current evidence belongs in verification output, not in the source archive.

The two files in `releases/` are machine data, not additional manuals: [source manifest](releases/CONSOLIDATED_MANIFEST.json) and [release policy](releases/RELEASE_POLICY.json).
