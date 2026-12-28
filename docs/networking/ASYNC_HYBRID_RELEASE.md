# TJ asynchronous TCP/HTTP shared-scheduler release

This source release builds on the native `bytes`/`bytearray`, compiler-root GC,
interface/trait, multi-file binary storage, and IPv4 DHT contact-cache work.
It does not change the GC root-tracing architecture or add an external GC.

## What changed

* The CLI races up to two initial numeric-address TCP connections and their
  independent handshakes, subject to the configured peer limit. IPv4 and IPv6
  endpoints are supported. It retains an unfinished handshake while an
  established peer downloads. Additional peers use nonblocking connections and
  queued partial writes, with per-connection deadlines.
* The single-file downloader starts parallel HTTP range requests before the
  initial handshakes have finished when usable web seeds exist. The HTTP and
  TCP paths share piece ownership. HTTP reserves up to eight untouched adjacent
  pieces, from the opposite end of the TCP selection cursor. Peer block requests
  and endgame duplicates cannot claim those pieces while reserved.
* Each HTTP response is bounded and checked against its expected SHA-1 before
  being written at the correct file offset. Only the successfully committed
  contiguous prefix is marked verified. Remaining reservations are released
  for retry by TCP or another HTTP URL. Failed batches have bounded retries.
* Cancellation removes native curl handles and releases their response buffers.
  No HTTP worker writes asynchronously into TJ's disk storage; the VM/native
  mutator commits results during polling. Existing-file rehash and corrupted
  piece repair are preserved. HTTP verification feeds the same progress and
  upload bookkeeping as TCP.

## Native API (also supported by the Go interpreter)

```tj
let started = httpSeedBatchStart(url, destination, offset, pieceLength, totalLength, concatenatedPieceHashes)
if started == 1:
    var result = httpSeedBatchPoll(0)
    while result < 0:
        result = httpSeedBatchPoll(10)
```

`httpSeedBatchStart` returns 1 when it accepted a batch, or 0 if busy,
unsupported, or invalid. It accepts 1–8 concatenated lowercase SHA-1 hex hashes
(40 characters each), pieces up to 4 MiB, and no more than 16 MiB of requested
payload in one batch. The last piece may be shorter. There is one active batch
per native process or Go VM. `httpSeedBatchPoll(timeoutMs)` accepts 0–50 ms;
-1 means pending, and 0–8 is the count of verified, successfully written
pieces in the contiguous prefix. 0 also means no active batch. The native
network readiness wait is bounded by the requested timeout; local disk
hashing/writing is synchronous. `httpSeedBatchCancel()` returns 1 if it cancelled
an active batch, or 0 if no batch was active. Cancellation does not roll back
pieces committed by an earlier completed poll. The Go VM permits an immediate
restart with bounded retiring worker batches; repeated cancel/restart loops may
receive a busy response until cancelled workers retire.

The native implementation uses dynamically loaded libcurl and requires
`CURL_VERSION_ASYNCHDNS` for the asynchronous path. TLS peer/hostname checks
remain enabled. Native callback buffers are transport-owned allocations with a
hard payload limit; they contain no TJ heap references and survive GC safe
points without pinning managed memory. The existing synchronous HTTP path is
retained for web-seed-only fallback if asynchronous transport is unavailable.

## Rebuild and test on macOS/Linux

Extract the archive to a fresh directory and preserve the Debian-tested backup.

```sh
cd tj-src
unset TJ_DISABLE_GC TJ_REQUIRE_GC TJ_GC_STATUS TJ_GC_TRACE TJ_GC_STRESS_EVERY TJ_GC_MIN_BYTES
TJ_GC_MIN_BYTES=67108864 sh selfhost/bootstrap.sh
sh scripts/test/test-native-gc.sh
sh scripts/test/test-native-bytearray.sh
python3 tests/interfaces_traits_integration.py ./tjc ./tjc-stage2-rebuilt
sh scripts/test/test-hybrid-network.sh
```

The bootstrap threshold override affects compiler/test processes launched by
that command only; it does not disable GC. The hybrid script clears overrides,
requires native GC, tests the asynchronous API under forced GC, and leaves both
`tj-torrent` and `tj-torrent-stage2` in the source directory. By default it also
runs a 128 MiB local range-server test. To test the same approximate scale as
Debian, use `TJ_WEBSEED_TEST_MIB=704 sh scripts/test/test-hybrid-network.sh`. The new tests use
loopback fixtures and do not depend on external trackers or seeders.

## Limits and pending work

* The hybrid HTTP/TCP path currently supports **single-file** v1 torrents with
  supported BEP 19 HTTP/HTTPS web seeds and pieces no larger than 4 MiB. Native
  multi-file peer storage remains supported, but multi-file web-seed mapping is
  not implemented. The initial connection race has two slots; additional
  connections are initiated one at a time while active transfers continue.
* The TCP and curl transports are interleaved by the scheduler with short
  readiness waits, not registered in one shared OS poll descriptor set. Tracker
  announces, DHT lookups, disk operations and some legacy helpers can still
  block for their bounded timeouts. A synchronous web-only fallback remains
  when needed. Therefore not every networking operation is asynchronous.
* Complete persistent IPv4/IPv6 routing buckets, persistent DHT node identity,
  contact expiration and BEP 11 peer exchange are still pending. This release
  preserves the earlier IPv4 cache and BEP 10 flag correction, not full DHT/PEX.
* Stage-2 code-generation optimization and remaining legacy hex paths are
  outstanding. No claim of improved public-network throughput is made.
* Linux verification is documented in LINUX_HYBRID_VERIFICATION.txt. This exact
  archive has not been tested on macOS. The mixed-source test requires libcurl
  with asynchronous DNS support; a failure there must not be treated as a pass
  via the older synchronous fallback.
