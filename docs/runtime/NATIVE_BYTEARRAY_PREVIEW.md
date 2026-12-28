# Native bytearray and binary peer pipeline preview

This source update adds a mutable binary object to both LLVM compiler stages,
the C runtime and the Go bytecode interpreter. `bytearray()` creates an empty
buffer; `bytearray(n)` creates a zero-filled buffer. Buffer operations have a
64 MiB logical size limit. `reserve` changes capacity without changing length.
`append`, `extend`, `writeAt`, `consume`, `clear` and `reserve` return true on
success and raise an error on invalid operations. `readAt` returns an immutable
copy. `freeze()` or `bytes(buffer)` creates an immutable snapshot. `hex()` is
explicit formatting. Use `asBytearray(anyValue)` or `asBytes(anyValue)` for
checked, nonconverting retrieval from a heterogeneous collection. Mutable
buffers preserve reference identity. Direct indexing syntax for bytearray is
not added by this preview; use readAt/writeAt.

The native runtime retains the existing single-mutator compiler-root GC.
Mutable payload storage is atomic managed memory and the owner is traced.
The Go interpreter supports mutable buffers in its arena; its existing immutable
bytes representation still uses interned raw strings, so interpreter memory
behavior is not identical to native execution.

## Main torrent path

The asynchronous peer session uses mutable receive and event buffers held in
`map[string]any` across ticks. Queue consumption uses a cursor. The binary
frame decoder returns native piece payloads. Active pieces are lazily allocated
mutable buffers with separate received-block markers. Completed disk-backed
pieces are hashed and committed directly, and the active buffer reference is
cleared. Failed verification and disk writes clear the buffer and retry markers.
The normal disk-backed upload path also uses native payloads.

Compatibility limitations: older synchronous peer/frame APIs and standalone
polling helpers retain hex interfaces; bitfield metadata and legacy in-memory /
multi-file resume and upload paths still use hex. The peer-session store/restore
map now has type `map[string]any`. The active piece buffer size is capped at
64 MiB per piece; an aggregate in-flight memory budget is not implemented yet.
Full asynchronous connect/handshake, concurrent peer/web-seed scheduling, full
DHT buckets and advanced PEX remain future work.

## Linux results for this update

- Stage 0 native bytearray fixture: 3426 forced collections, PASS.
- Stage 2 native bytearray fixture: 3698 forced collections, PASS.
- Go interpreter container, alias, snapshot, range and collection regression: PASS.
- Stage 0 and stage 2 buffered 130-frame regression: PASS.
- Stage 0 local 24 MiB download: 384 pieces, 7.65 s, peak RSS 24.4 MiB, PASS.
- Stage 2 local 24 MiB download: 384 pieces, 13.54 s, peak RSS 25.3 MiB, PASS.
- Both clients: existing-file rehash, corrupted-piece repair, parallel web seeds,
  SHA-1 rejection and exact final file: PASS.
- Stage 0 download engine, validation and native TCP/binary I/O tests: PASS.
- Both compiler stages: interface/trait positive and five negative cases: PASS.
- Both compiler stages: existing GC roots regression (1946 and 1977 collections): PASS.
- Fresh stage 1 built stage 2. Full fixed-point bootstrap comparison and all
  other regressions were not rerun. macOS and public large-file tests pending.
- The initial stage-2 full torrent build timed out. Stage-2 IR generation with
  `TJ_GC_MIN_BYTES=67108864` for the compiler process, followed by separate
  clang linking, succeeded. The download tests used normal GC settings.

## Rebuild and test

Extract into a separate directory. Top-level generated Linux executables are
not included. Build both compiler stages before using the new syntax:

```sh
sh REBUILD_TJ_TORRENT_MACOS.sh
sh selfhost/bootstrap.sh
sh scripts/test/test-native-bytearray.sh
TJ_PATH=. TJ_GC_MIN_BYTES=67108864 ./tjc-stage2-rebuilt build examples/tj-torrent.tj -o tj-torrent-stage2
python3 tests/bittorrent_multipiece_integration.py ./tj-torrent ./tj-torrent-stage2
python3 tests/bittorrent_webseed_integration.py ./tj-torrent ./tj-torrent-stage2
```

The raised GC threshold above is only for the compiler invocation, not the
client. Keep the Mac-verified baseline until this preview passes locally.
