# TJ networking update — November 24, 2026

## Rebuild on macOS

From this source directory:

```sh
sh REBUILD_TJ_TORRENT_MACOS.sh
sh selfhost/bootstrap.sh
TJ_PATH=. ./tjc-stage2-rebuilt build examples/tj-torrent.tj -o tj-torrent-stage2
python3 tests/bittorrent_webseed_integration.py ./tj-torrent ./tj-torrent-stage2
python3 tests/bittorrent_cli_integration.py ./tj-torrent ./tj-torrent-stage2
```

Use a fresh destination for the first public download test. A seed duration of zero exits after completion:

```sh
./tj-torrent download "$HOME/Downloads/debian-13.8.0-arm64-netinst.iso.torrent" ./debian-tj.iso 5000 8 0
```

## Changes

- Parse BEP 19 `url-list` strings and lists; single-file web-seed fallback when no peers connect or a peer download fails. Verify each range against SHA-1 and write directly at its destination offset. Restart rechecks on-disk ranges before requesting them again. Up to 4 MiB per piece. HTTP/S only, TLS verification enabled, bounded redirects and no downgrade from an initial HTTPS URL.
- New `httpSeedPiece(url, path, offset, length, total, hash)` primitive in the native runtime, embedded runtime, Go checker/code generator/interpreter, and self-hosted checker/code generator.
- UDP tracker address-family selection; IPv6 records no longer decoded as six-byte IPv4 records. IPv4 is tried first, then IPv6 on failure. A tracker that succeeds over IPv4 is not also queried over IPv6.
- DHT response transaction/type/node-ID validation, separate mixed-family peer values, IPv6 node handling, bounded lookup, reply counts and no DHT for private torrents.
- Begin servicing peer sessions after the first successful handshake, attempt additional candidates between service cycles, one bounded rediscovery round if all peers disconnect, then exit/save rather than spin. Handshake read deadline and native socket send/receive timeouts.

## Linux tests

Passed: `go test ./...`, full stage-2 bootstrap and conformance tests before the final runtime-only redirect adjustment, CLI local peer downloads both compilers, web-seed range/corruption/restart tests both compilers after final runtime adjustment, mixed-family DHT and IPv6 UDP tracker tests both compilers. The broader network script exceeded its execution time allowance after passing peer connection, peer wire, scheduling, resume, download and multi-file tests. Not a complete suite pass.

## Limitations

Public swarm downloading and macOS testing remain unverified in this environment. Web seeds are sequential, single-file only, with pieces <= 4 MiB; no parallel peer/web-seed mixing or web-seed-only peer uploading. The ordinary peer transfer path still uses hex buffers and retains allocations. Peer connection attempts and DHT are interleaved/bounded, not fully asynchronous. DHT is a bounded lookup, not a persistent Kademlia routing table. Recovery refresh is limited to one round after all sessions are lost; no periodic background discovery while connected. Interfaces, traits, complete native binary migration and general garbage collection remain unfinished.
