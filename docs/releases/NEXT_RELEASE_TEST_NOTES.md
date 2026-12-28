# TJ performance and language development release

This release keeps the compiler-root GC design of the macOS-verified Tiny Core
baseline. Native runtime source and its embedded copy are identical. GC default
minimum threshold is 8 MiB. The collector is nonmoving, uses compiler-generated
roots with conservative heap tracing, and supports one mutator thread.
No Boehm dependency is required.

## Linux validation of this feature-enabled tree

- `go test ./...`: PASS.
- `sh selfhost/bootstrap.sh`: PASS, including reproducible stage-2 rebuild,
  CLI compatibility, generated conformance (24 valid programs plus invalid cases),
  and print semantics.
- `sh scripts/test/test-native-gc.sh`: PASS for both stages. Stage 0: 1946 collections,
  final live heap 3388 B. Stage 2: 1977 collections, final live heap 3847 B.
- `python3 tests/interfaces_traits_integration.py ./tjc ./tjc-stage2-rebuilt`:
  PASS for both native compilers. Interface dispatch, inherited implementations,
  stateless trait composition, forced GC, and five negative cases.
- The interface/trait example also runs using stage-0 `run`.
- `bittorrent_multipiece_integration.py`: PASS on both final native clients.
  24 MiB, 384 verified pieces, exact file, existing-file rehash and single-piece
  corruption repair. Stage 0: 9.36 seconds / 25.6 MiB peak RSS.
  Stage 2: 14.86 seconds / 26.6 MiB peak RSS.
- `bittorrent_webseed_integration.py`: PASS on both final native clients,
  overlapping HTTP ranges, SHA-1 rejection, exact file and disk resume.
- `bittorrent_cli_integration.py`: PASS on both final native clients.

The timings are Linux local fixture measurements, not internet speeds. The
parallel web-seed fallback uses up to eight simultaneous ranges with a 16 MiB
aggregate piece-buffer budget. Persistent HTTP connections and direct binary
HTTP hashing avoid unnecessary conversions. Legacy peer protocol and block
storage paths still contain hex strings. Full binary migration, fully asynchronous
networking, concurrent peer/web-seed operation, persistent DHT routing, improved
peer exchange and large-file stress validation remain incomplete. Interfaces
and traits are the tested subset described in README, not a general-purpose
multiple-inheritance system. macOS testing of this new release remains pending.

## Clean macOS build and validation

Extract in a fresh directory; keep the known-good source backup. Run from the
new `tj-src` directory. Go, Clang, Python 3 and the normal platform libcurl build
requirements are needed. Do not enable GC diagnostic output for bootstrap.

```sh
unset TJ_DISABLE_GC TJ_REQUIRE_GC TJ_GC_STATUS TJ_GC_TRACE TJ_GC_STRESS_EVERY TJ_GC_MIN_BYTES
sh REBUILD_TJ_TORRENT_MACOS.sh
sh selfhost/bootstrap.sh
sh scripts/test/test-native-gc.sh
python3 tests/interfaces_traits_integration.py ./tjc ./tjc-stage2-rebuilt
TJ_PATH=. ./tjc-stage2-rebuilt build examples/tj-torrent.tj -o tj-torrent-stage2
python3 tests/bittorrent_multipiece_integration.py ./tj-torrent ./tj-torrent-stage2
python3 tests/bittorrent_webseed_integration.py ./tj-torrent ./tj-torrent-stage2
python3 tests/bittorrent_cli_integration.py ./tj-torrent ./tj-torrent-stage2
```

Use distinct output files and run sequentially, with Transmission paused to
avoid influencing the benchmark. Use `TJ_REQUIRE_GC=1` to ensure GC remains
on. For the same Tiny Core fixture, compare both outputs against the previously
verified SHA-256 f26ca71a1bb8534ebad65a5df844d6adc4aba7252910186bef8623d86855db08.
Use `TJ_GC_TRACE=1` only for a diagnostic run; tracing adds I/O overhead.
