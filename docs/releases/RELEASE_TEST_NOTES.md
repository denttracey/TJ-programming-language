# TJ development snapshot (2026-11-24)

This is a partial development release, not a completed interface/trait release.

Included: prior native bytes and Python-style binary methods, super/static methods,
chained methods, native map indexing and scheduling changes, native-byte bencode
and torrent metadata parsing. Legacy hex protocol fields remain for compatibility.
Interfaces and traits are not implemented. Socket and piece storage binary migration
is not complete. macOS and public swarm downloads are not verified.

Linux checks in this turn: `go test ./...`, native bencode regression under both
compilers, and `tests/bittorrent_cli_integration.py` with both native CLI builds
(local tracker, two peers, verified output). Existing bootstrap logs from the
working tree also recorded a successful self-host rebuild before these library-only
changes. Rebuild locally using the steps below; bundled binaries are not included.

## Build

Install Go, clang and Python 3. On macOS clang is available through Xcode command
line tools (`xcode-select --install`). From the extracted tj-src directory:

```
sh selfhost/bootstrap.sh
sh REBUILD_TJ_TORRENT_MACOS.sh
TJ_PATH=. ./tjc-stage2-rebuilt build examples/tj-torrent.tj -o tj-torrent-stage2
```

Test with a torrent you have permission to download, using a quoted real path:

```
./tj-torrent-stage2 download '/path/to/file.torrent' '/path/to/output' 5000 32 300
```

For a controlled integration test:

```
python3 tests/bittorrent_cli_integration.py ./tj-torrent ./tj-torrent-stage2
```
