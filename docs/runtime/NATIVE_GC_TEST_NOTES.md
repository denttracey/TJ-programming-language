# Native compiler-root GC correction

This release replaces platform-specific conservative stack/register capture with compiler-generated shadow-stack roots in both LLVM generators and moves collection to generated call-boundary safe points. The native runtime no longer collects in the middle of a C helper, so its temporary buffers remain valid. Heap traversal is still conservative and non-moving; each static root site may retain its last value until overwritten or the function exits. The runtime supports one mutator thread. No external GC is required. The Go interpreter retains its own memory manager.

The stage-0 generator also hoists fixed-size allocas to the entry block. The self-hosted generator copies its catch-label list before pushing a new handler, preventing stale exception labels. The multi-piece regression measures Linux high-water RSS and sampled macOS RSS, and no longer silently accepts missing RSS on a sustained run. Its default requires GC; an intentional diagnostic without GC can use TJ_REQUIRE_GC=0 TJ_DISABLE_GC=1.

## Linux validation

- `go test ./...`: passed, including a new forced-collection compiler-root test.
- `sh selfhost/bootstrap.sh`: passed after the catch-handler correction, including stage-2 binary reproducibility, CLI compatibility and 24 valid conformance programs plus invalid cases.
- `sh scripts/test/test-native-gc.sh`: passed with both current compilers. Stage 0: 1,946 collections, final live heap 3,388 bytes. Stage 2: 1,977 collections, final live heap 3,847 bytes.
- Synthetic TCP multi-piece integration (24 MiB, 384 pieces, GC enabled, before the separate catch-handler correction): stage 0 20.28 s / 27.0 MiB peak RSS; stage 2 28.56 s / 27.4 MiB peak RSS. Both passed exact payload comparison, early piece completion, existing-file rehash and single corrupted-piece repair. The catch-label fix was subsequently verified by the full bootstrap and root stress tests.

## macOS clean build

Extract to a fresh directory, not over the previous source tree. Run the following from the extracted `tj-src` directory:

```sh
unset TJ_DISABLE_GC TJ_REQUIRE_GC TJ_GC_STATUS TJ_GC_TRACE TJ_GC_STRESS_EVERY TJ_GC_MIN_BYTES
sh REBUILD_TJ_TORRENT_MACOS.sh
sh selfhost/bootstrap.sh
sh scripts/test/test-native-gc.sh
TJ_PATH=. ./tjc-stage2-rebuilt build examples/tj-torrent.tj -o tj-torrent-stage2
TJ_GC_STATUS=1 python3 tests/bittorrent_multipiece_integration.py ./tj-torrent ./tj-torrent-stage2
```

Do not set GC status/trace environment variables for the bootstrap, because CLI diagnostic-comparison tests compare stderr. For a public torrent test, use a new output filename and a legal download. For example:

```sh
TJ_REQUIRE_GC=1 TJ_GC_STATUS=1 TJ_GC_TRACE=1 ./tj-torrent download ~/Downloads/TinyCore*.torrent ./tinycore-shadow-gc.iso 5000 8 0
```

macOS behavior is not yet verified; these are Linux results. Native GC throughput is slower than GC-disabled transfers; further optimization and precise heap tracing are pending. Full native binary migration, parallel web seeds, fully asynchronous networking, interfaces and traits are not completed by this targeted GC correction.
