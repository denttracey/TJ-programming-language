# TJ incremental networking preview

Based on the exact source archive `tj-src-performance-interfaces-traits.zip`
that was tested on macOS with Tiny Core and Debian. Only `lib/bt_async.tj`
and `lib/bt_client.tj` differ from that archive; runtime/compiler code is
unchanged. This is an incremental preview, not a complete networking release.

## Changes

* Drain buffered peer frames before polling again; batch consumption and reduce
  avoidable blocking in peer polling (previous development-tree changes).
* Opt-in persistent IPv4 DHT contact cache: set `TJ_DHT_CACHE` to a dedicated
  writable local file, e.g. `$HOME/.tj-dht-contacts.bin`. Unset to disable.
  It stores up to 32 compact IPv4 endpoints (192 bytes maximum when saved),
  prioritizes one cached endpoint then the four bootstrap routers, ignores
  duplicates and unusable endpoints, and saves endpoints that returned valid
  DHT replies. Previously cached entries may be retained; referrals alone do
  not become new persisted entries. Cached endpoints are queried again before
  their peer results can be used. No successful numeric contact means no rewrite.
  Do not point the cache at a valuable file. The file is not an authenticated
  database and does not support simultaneous writers, atomic writes, expiry,
  IPv6 persistence, node-ID persistence, or full BEP 5 k-buckets.

## Linux verification in this update

* DHT cache fixture, stage 0 and stage 2: PASS under forced GC. Seeded duplicate,
  invalid and partial records; local UDP response; cache rewrite; second process
  reuse; exact cache contents. No public DHT service was queried by this test.
* Full stage-0 torrent: 24 MiB, 384 verified pieces, 9.21 s, 26.1 MiB peak RSS;
  existing-file rehash and corrupt piece repair PASS; parallel web seed PASS.
* Full stage-2 torrent: 24 MiB, 384 verified pieces, 14.19 s, 26.0 MiB peak RSS;
  existing-file rehash and corrupt piece repair PASS; parallel web seed PASS.
  Stage-2 driver exceeded the execution window after generating LLVM and an
  object file; that object was successfully linked separately using the same
  native runtime. A fresh end-to-end driver build remains to be verified.
* Stage-2 codegen issue observed with `.isdigit()` directly on an indexed
  element; avoided in new code via explicit decimal parsing. Not fixed in
  compiler itself. Full bootstrap/interface/trait/GC suites not rerun in this
  update; their source is unchanged from the previous release.

## macOS testing (fresh directory, retain stable backup)

```sh
sh REBUILD_TJ_TORRENT_MACOS.sh
sh selfhost/bootstrap.sh
TJ_PATH=. ./tjc build examples/bt_dht_cache_test.tj -o /tmp/tj-dht-cache0
TJ_PATH=. ./tjc-stage2-rebuilt build examples/bt_dht_cache_test.tj -o /tmp/tj-dht-cache2
python3 tests/bittorrent_dht_cache_integration.py /tmp/tj-dht-cache0 /tmp/tj-dht-cache2
TJ_PATH=. ./tjc-stage2-rebuilt build examples/tj-torrent.tj -o tj-torrent-stage2
python3 tests/bittorrent_multipiece_integration.py ./tj-torrent ./tj-torrent-stage2
python3 tests/bittorrent_webseed_integration.py ./tj-torrent ./tj-torrent-stage2
```

Pending: complete native bytes migration, nonblocking connection/handshake/send,
peer+web-seed scheduling, full persistent DHT routing table, advanced peer
exchange, stage-2 optimization. Do not treat this preview as completing these.
