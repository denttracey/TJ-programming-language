# TJ documentation

Historical preview notes are retained. Commands in archived notes generally assume the repository root.

## Benchmarks

- [BENCHMARKS](benchmarks/BENCHMARKS.md)

## Compiler

- [Go compiler environment settings](guides/COMPILER_ENVIRONMENT.md)
- [Bootstrap and reproducibility](compiler/BOOTSTRAP.md)
- [Architecture and language migration](compiler/LANGUAGE_ARCHITECTURE_MIGRATION.md)
- [Language semantics follow-ups](compiler/LANGUAGE_SEMANTICS_FOLLOWUPS.md)
- [Optimization roadmap](compiler/OPTIMIZATION_ROADMAP.md)
- [Maintainability gate](compiler/MAINTAINABILITY_GATE.md)
- [Self-hosting status](compiler/SELF_HOSTING_STATUS.md)
- [Compiler historical changelog](../CHANGELOG.md#compiler-history)

## Guides

- [Native standard libraries](guides/STANDARD_LIBRARIES_TJ.md)

- [Mutable module globals and synchronization](guides/MODULE_GLOBALS.md)
- [YAML safe configuration APIs](guides/YAML_TJ.md)

- [Native math library (Phase G)](guides/MATH_TJ.md)
- [Concurrent TCP/TLS, JSON, HTTP and web preview (Phase I)](guides/WEB_TJ.md)
- [Postfix propagation edge qualification](compiler/PROPAGATION_EDGES.md)

- [MACOS_BOOTSTRAP_FIX3](guides/MACOS_BOOTSTRAP_FIX3.md)
- [MACOS_BOOTSTRAP_NOTES](guides/MACOS_BOOTSTRAP_NOTES.md)
- [TESTING](guides/TESTING.md)

## Networking

- [ASYNC_HYBRID_RELEASE](networking/ASYNC_HYBRID_RELEASE.md)
- [BITTORRENT_IMPLEMENTATION_STATUS](networking/BITTORRENT_IMPLEMENTATION_STATUS.md)
- [BITTORRENT_TJ](networking/BITTORRENT_TJ.md)
- [DHT_CACHE_PREVIEW](networking/DHT_CACHE_PREVIEW.md)
- [INDEXED_METHODS_POLL_PREVIEW](networking/INDEXED_METHODS_POLL_PREVIEW.md)
- [MANAGED_DISCOVERY_RELEASE](networking/MANAGED_DISCOVERY_RELEASE.md)
- [NETWORKING_UPDATE](networking/NETWORKING_UPDATE.md)

## Releases

- [R56 compiler and native aggregate ABI preview](releases/R56.md)
- [R55.2 archive performance preview](releases/R55.2.md)
- [R55.1 archive browser preview](releases/R55.1.md)
- [R55 streaming archive preview](releases/R55.md)
- [R54 archive manager preview](releases/R54.md)
- [R53 regex and AES hardening preview](releases/R53.md)
- [R52 native standard libraries preview](releases/R52.md)

- [R51 source cleanup preview](releases/R51.md)

- [R50 web, native GUI and runtime preview](releases/R50.md)

- [CHANGELOG](../CHANGELOG.md#historical-release-history)
- [NEXT_RELEASE_TEST_NOTES](releases/NEXT_RELEASE_TEST_NOTES.md)
- [RELEASE_TEST_NOTES](releases/RELEASE_TEST_NOTES.md)

## Runtime

- [ADAPTIVE_SCHEDULER_PREVIEW](runtime/ADAPTIVE_SCHEDULER_PREVIEW.md)
- [GC_MARKING_REACTOR_PREVIEW](runtime/GC_MARKING_REACTOR_PREVIEW.md)
- [GC_REACTOR_FIX_PREVIEW](runtime/GC_REACTOR_FIX_PREVIEW.md)
- [NATIVE_BYTEARRAY_PREVIEW](runtime/NATIVE_BYTEARRAY_PREVIEW.md)
- [NATIVE_GC_TEST_NOTES](runtime/NATIVE_GC_TEST_NOTES.md)
- [NATIVE_LIGHTWEIGHT_RUNTIME](runtime/NATIVE_LIGHTWEIGHT_RUNTIME.md)
- [NATIVE_MANAGED_PARALLEL_PREVIEW](runtime/NATIVE_MANAGED_PARALLEL_PREVIEW.md)
- [NATIVE_PARALLEL_PREVIEW](runtime/NATIVE_PARALLEL_PREVIEW.md)
- [NATIVE_RUNTIME_OPTIMIZATION_NEXT](runtime/NATIVE_RUNTIME_OPTIMIZATION_NEXT.md)
- [NATIVE_RUNTIME_OPTIMIZATION_PREVIEW](runtime/NATIVE_RUNTIME_OPTIMIZATION_PREVIEW.md)
- [PARALLEL_GC_PREVIEW](runtime/PARALLEL_GC_PREVIEW.md)
- [PERSISTENT_GC_PREVIEW](runtime/PERSISTENT_GC_PREVIEW.md)
- [RUNTIME_COORDINATION_PREVIEW](runtime/RUNTIME_COORDINATION_PREVIEW.md)
- [RUNTIME_LIFECYCLE_PREVIEW](runtime/RUNTIME_LIFECYCLE_PREVIEW.md)

## Verification

- [Test and benchmark layout](guides/TESTING_TJ.md)

Historical and current raw test logs are distributed in the separate verification archive; they are not part of the clean source tree.

- [GC tuning and qualification preview](runtime/GC_TUNING_PREVIEW.md)

- [Phase 6 call optimization preview](../CHANGELOG.md#compiler-history-phase6-call-optimization-preview)

- [A–E typed protocol, tuples and map snapshots preview](../CHANGELOG.md#compiler-history-phase-ad-e-typed-protocol-tuples-preview)
