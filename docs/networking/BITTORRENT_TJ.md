# BitTorrent support in TJ

TJ now includes a BitTorrent v1 protocol foundation and network helpers written
in TJ, with a small UDP datagram primitive in the runtime. Binary protocol data
is represented as hexadecimal strings so embedded NUL bytes remain safe.

## Runtime network functions

| Function | Result | Description |
|---|---|---|
| `tcpConnect(host, port)` | `int` | Opens a TCP connection; returns a socket handle or `-1` |
| `httpsGetHex(url)` | `string` | Performs a verified HTTPS GET and returns `status|bodyHex` (or `0|errorHex` on a reported transport failure) |
| `tcpSendHex(handle, hex)` | `bool` | Sends bytes represented as hex |
| `tcpRecvHex(handle, maxBytes)` | `string` | Receives up to `maxBytes`, returned as hex; call repeatedly for streams |
| `tcpClose(handle)` | `bool` | Closes a TCP handle |
| `udpExchangeHex(host, port, payloadHex, timeoutMs)` | `string` | Sends one UDP datagram and returns one response datagram as hex; empty on timeout/error |
| `sha1Hex(hex)` | `string` | SHA-1 of decoded hex bytes |
| `readFileHex(path)` | `string` | Reads arbitrary file bytes as hex |
| `writeFileHex(path, hex)` | `bool` | Writes decoded hex bytes exactly |
| `hexToText(hex)` | `string` | Converts hex-encoded text bytes to a TJ string |

`udpExchangeHex` is implemented for both the Go stage-0 compiler/runtime and
the self-hosted compiler's native LLVM runtime ABI. It uses a connected UDP
socket and a caller-specified receive timeout.

`httpsGetHex` uses Go's standard HTTPS client in the Go runtime. Native LLVM
executables dynamically load the system `libcurl` library, so curl is not a
link-time dependency. TLS certificate-chain and hostname verification stay
enabled; the system trust store is used by default. `SSL_CERT_FILE` can point to a PEM trust bundle; the native libcurl path also
accepts `CURL_CA_BUNDLE`. Requests have a 20-second
timeout and a 4 MiB response limit. Redirects are not followed, preventing an
HTTPS tracker from silently downgrading to plain HTTP.

## Existing metadata and peer-wire support

- `lib/bencode.tj`: Bencode validation, traversal, and binary-safe string access.
- `lib/torrent.tj`: `.torrent` metadata extraction and SHA-1 over the exact
  original encoded `info` dictionary.
- `lib/bittorrent.tj`: v1 handshake, keep-alive, interested/not-interested,
  have, request, cancel, and SHA-1 helpers.

## Network and discovery module

Import `lib/bittorrent` for these functions:

- `magnetParse(uri)`: extracts a v1 `btih` info hash (40-character hex or
  32-character Base32), display name, and tracker URLs from a magnet URI.
- `btHttpTrackerAnnounce(...)`: HTTP and HTTPS tracker announce using a compact peer
  response. Info hash and peer ID are percent-encoded byte-for-byte.
- `btUdpTrackerAnnounce(...)`: BEP 15 UDP tracker connect and announce.
- `dhtPing(...)`: sends a BEP 5 ping query.
- `dhtGetPeers(...)`: sends a BEP 5 `get_peers` query and extracts peer values,
  token, and compact routing nodes from a DHT response.
- `dhtAnnouncePeer(...)`: sends a BEP 5 `announce_peer` query using a token
  returned by `get_peers`.
- `btCompactPeers`, `btCompactPeerAt`, `btCompactPeerCount`: decode compact
  IPv4 peer records into `address:port` strings.
- `btBitfieldHas`, `btBitfieldCount`, `btParseBitfieldMessage`: parse BEP 3
  MSB-first bitfields and peer-wire bitfield messages.
- `btSelectRarestPiece`: chooses the rarest currently available piece from
  peer bitfields, skipping pieces already marked complete.

Example:

```tj
import "lib/bittorrent"

fn main():
    let magnet = magnetParse("magnet:?xt=urn:btih:37a6be7cc60aae45e6fc7e669b32663a296e4efd")
    if magnet["ok"] == true:
        println(magnet["infoHashHex"])
```


## Peer-wire protocol and connection manager

The native TJ API now includes a synchronous TCP peer manager and BEP 3/BEP 6
message codec. It does not call libtorrent or Python.

- `btPeerConnect(host, port, infoHashHex, peerIdHex)`: opens TCP, sends the
  68-byte handshake, reads the complete response even when TCP fragments it,
  validates protocol and info hash, and returns a peer-state map.
- `btPeerClose(peer)`, `btPeerSend(peer, frameHex)`, and `btPeerReceive(peer)`:
  manage the socket and read one complete length-prefixed peer message.
- `btPeerDecodeFrame(frameHex)`: strictly decodes keep-alive, choke, unchoke,
  interested, not-interested, have, bitfield, request, piece, cancel, port,
  suggest-piece, have-all, have-none, reject-request, allowed-fast, and
  extended messages. Unknown message IDs are returned with their raw payload.
- `btPeerApplyMessage(peer, message)`: updates choke, interest, bitfield, and
  have state. Store the returned map as the peer's updated state.
- Send helpers include keep-alive, choke/unchoke, interested/not-interested,
  have, bitfield, request, piece, cancel, reject-request, port, and extended.
- `btPeerSupportsExtension(peer)` and `btPeerSupportsFastExtension(peer)`
  inspect handshake reserved bits.

Example connection flow:

```tj
import "lib/bittorrent"

fn main():
    let peer = btPeerConnect("127.0.0.1", 6881, INFO_HASH_HEX, PEER_ID_HEX)
    if peer["ok"] == true:
        btPeerSendInterested(peer)
        let message = btPeerReceive(peer)
        let updatedPeer = btPeerApplyMessage(peer, message)
        btPeerClose(updatedPeer)
```

The `btPeerReceive` API is synchronous. For application event
loops, import `lib/bt_async` and call `btPeerEventLoopStep(peer, timeoutMs)`.
It uses `tcpPollReadable` to avoid blocking on an idle socket, accumulates
fragmented frames in `peer["rxBuffer"]`, decodes up to 64 complete messages per
step, applies choke/unchoke/bitfield/have state, and returns the updated peer
map with `eventCount`, `lastMessage`, and `lastMessageData`. Every complete
frame is also retained in `peer["eventFrames"]`; drain it with
`btPeerEventQueuePop(peer)`. The helper sets `queueReady`, `queuedType`,
`queuedPiece`, `queuedBegin`, `queuedBlockBytes`, and `queuedBitfield` on the peer
map. Pass piece bytes to `btDownloadAcceptBlockBytes` to feed the block engine.
This queue prevents multiple frames received in one socket read from being
lost. For a multi-peer polling loop, pass the connected file descriptors to
`btEventLoopBuffersCreate(fds)`, then call `btEventLoopPoll(fds, buffers,
timeoutMs)`. It polls every fd without blocking, optionally waits once on the
first fd when no peers are ready, and appends complete frames to per-peer
queues. Retrieve frames with `btEventLoopPop(buffers, peerIndex)`, decode with
`btPeerDecodeFrame`, and apply them with `btPeerApplyMessage`. This is a
cooperative single-threaded poll loop; it does not create background threads.

## Block download engine

Import `lib/bt_download` (which imports `lib/bittorrent`). The v1 engine supports single-file and multi-file torrents and provides:

- `btDownloadCreate(torrent, destination)`: initializes the piece/block state
  from a typed `Torrent` obtained by exhaustively matching `torrentFromBytes` or `torrentRead`. Use `btDownloadResult` for the complete client workflow.
- `btDownloadSchedulePeer(engine, peer, peerIndex, maxOutstandingPerPeer)`:
  sends eligible 16 KiB-or-smaller block requests to one unchoked peer.
  Call it for each connected peer. The scheduler tracks per-peer availability
  and selects the least-available unfinished pieces first; ties rotate to avoid
  always favoring low piece indexes. Request windows adapt between 2 and 16
  based on observed bytes-per-tick throughput and peer fault history.
- `btDownloadAcceptBlockBytes(engine, peerIndex, piece, begin, blockBytes)`: accepts a decoded
  `piece` message only if it matches an outstanding request from that peer;
  assembles complete pieces and verifies their SHA-1 hashes against the
  torrent's `pieces` field.
- `btDownloadExpire(engine, requestKey, peer, peerIndex)`: sends cancel and
  releases one expired request. The caller supplies timeout/deadline policy.
- `btDownloadObservePeer(engine, peer, peerIndex)`: updates the availability
  index used by rarest-first selection. `btDownloadReleasePeer` also removes a
  disconnected peer's availability contribution.
- `btDownloadPeerWindow(engine, peerIndex)`: reports the adaptive request
  window for a peer; `btDownloadEndgameReady(engine)` reports whether the
  remaining-block threshold has activated endgame mode.
- `btDownloadSendPendingCancels(engine, peer, peerIndex)`: sends queued BEP 3
  cancel messages after another peer wins an endgame duplicate request.
- `btDownloadProgress(engine)`: reports verified bytes, percent, completed
  pieces, and outstanding request count. The engine exposes `complete`,
  `lastVerified`, and `lastError` for the most recent accepted block.

For single-file torrents, verified pieces are written in torrent order using
binary-safe `writeFileHex`; out-of-order pieces remain buffered until the
missing earlier pieces verify. Multi-file torrents are mapped from the global
piece stream to each file's offset and relative path. A file is written once
all pieces intersecting its byte range have passed SHA-1 verification. The
multi-file output root is `destination/torrent-name/`; unsafe absolute,
separator-containing, and parent-traversal paths are rejected.

`btDownloadSaveResume(engine)` writes a checksummed, generation-numbered
resume snapshot after each newly verified piece. It alternates between
`destination.tjresume.a` and `destination.tjresume.b`; a torn or corrupt newest
slot is rejected and the previous valid generation is used. The original `destination.tjresume` (`TJBTRESUME1`) format is no longer read. `btDownloadResume(torrent, destination)` restores only pieces
whose stored bytes still match the torrent's expected SHA-1 and then rebuilds
file output. Keep the resume slots alongside the destination until the
download is complete. Request keys use the form `pieceIndex:beginOffset`
(for example `3:16384`).

Example flow:

```tj
import "lib/bittorrent"
import "lib/bt_download"

fn main():
    match torrentRead("sample.torrent"):
        TorrentResult.Ok(torrent):
            let engine = btDownloadCreate(torrent, "downloads/sample.bin")
            println(engine.totalLength)
        Err(error):
            println(torrentDescribeError(error))
```

The block scheduler remains caller-driven. Combine it with
`btPeerEventLoopStep` to receive messages without blocking on idle peers; call
`btDownloadSchedulePeer` after unchoke/bitfield events and
`btDownloadAcceptBlockBytes` for each piece message.

When eight or fewer unreceived blocks remain (configurable through
`engine.endgameThreshold`), endgame mode permits one duplicate outstanding
request per block to a different peer. The first valid response wins; the
engine releases the other owner's request and queues a cancel for that peer.
Per-peer good-block, bad-block, throughput, and peer-contributed bad-piece
counters feed the adaptive request window and diagnostics. Hash failures penalize
peers that supplied the failed piece's blocks, while merely having an unrelated
outstanding request is not treated as proof of bad data. These reputation values
are local scheduling heuristics, not cryptographic identities or proof of intent.

## Test both compiler generations

From the project root:

```sh
sh scripts/test/test-bittorrent-network.sh
```

This runs the stage-0 Go compiler and bootstraps stage 1, stage 2, and the
rebuilt stage-2 compiler. It builds the same TJ protocol and block-engine tests
with stage 0 and stage 2, then uses local mock HTTP/UDP trackers, DHT nodes, and
TCP peers. The download integration test uses two mock peers and verifies
out-of-order piece assembly and SHA-1 checks. No public tracker, DHT node, or
torrent swarm is contacted by the test suite.

## Current limitations

This is a protocol and peer-discovery layer, not yet a complete downloader.

- HTTP and HTTPS tracker announces are supported. The plain HTTP socket path
  does not decode chunked transfer encoding; non-compact peer lists are not
  handled. Compact IPv4 `peers` responses are supported.
- UDP tracker connect/announce is implemented; scrape and IPv6 compact peer
  records are not implemented.
- Magnet parsing handles BitTorrent v1 `btih` hashes. BitTorrent v2/hybrid
  `btmh` and BEP 9 metadata exchange are not implemented.
- DHT implements single-node `ping`, `get_peers`, and token-based
  `announce_peer` queries. It does not yet
  maintain a routing table, bootstrap/iterate the Kademlia network, or perform
  BEP 42 node-ID validation. Applications must supply a reachable DHT node.
- Peer discovery decodes compact IPv4 peers from tracker and DHT replies.
  IPv6 peer records and peer connection scheduling are not implemented.
- Multi-file output and verified-piece resume are implemented for v1 torrents.
  Resume snapshots use alternating checksummed slots, but the runtime currently
  exposes whole-file writes rather than fsync/atomic-rename primitives; the
  alternating slots protect against a torn latest snapshot but cannot guarantee
  persistence through every storage-controller or power-loss scenario. Files
  are emitted once all intersecting pieces are verified; there is no disk
  preallocation or random-access partial-file writing yet.
- The peer event loop is cooperative and single-threaded. The application still
  drives ticks, schedules requests, chooses timeout policy, expires requests,
  and reconnects failed peers. It does not provide background worker threads or
  automatic reconnect/backoff.
- Single-file output currently rewrites the growing verified prefix through
  `writeFileHex`, which is correct but not optimized for very large downloads.
- TCP APIs are blocking. HTTP tracker announce currently relies on the tracker
  closing the connection after its response; there is no general HTTP client.

Use these modules only with torrents you are authorized to access.


## Native command-line downloader

A first end-to-end BitTorrent v1 command-line downloader is available in `examples/tj-torrent.tj`, with orchestration in `lib/bt_client.tj`. Build it with either compiler:

```sh
TJ_PATH=. ./tjc build examples/tj-torrent.tj -o dist/bin/tj-torrent
# or, after selfhost/bootstrap.sh:
TJ_PATH=. ./tjc-stage2-rebuilt build examples/tj-torrent.tj -o dist/bin/tj-torrent
```

Usage:

```sh
./dist/bin/tj-torrent download example.torrent downloads/my-file
```

The downloader reads a v1 `.torrent` file, announces to its primary HTTP or UDP tracker, tries returned compact IPv4 peers until one connects, performs the peer handshake, polls the peer event loop, requests blocks after unchoke, verifies completed pieces with SHA-1, writes single-file or multi-file output, and saves verified-piece resume state beside the destination as `.tjresume`. Running the same command again resumes verified pieces.

Current application-level limitations: this initial CLI downloads from one connected peer at a time; it does not yet aggregate multiple peers concurrently, listen for incoming peers, seed/upload, iterate announce-list tiers, retry tracker announces, bootstrap DHT from the CLI, or resolve magnet metadata. The underlying peer/block libraries support multiple peer request scheduling, but the CLI coordinator currently selects one peer to keep the end-to-end workflow deterministic. It supports BitTorrent v1 `.torrent` metadata and compact IPv4 peers; HTTPS tracker and v2 support remain unavailable.

## Expanded peer discovery

The download coordinator now walks the BEP 12 `announce-list` tiers after the
primary tracker, keeps trying trackers until it obtains peer records, and makes
a BEP 5 `get_peers` bootstrap query to `router.bittorrent.com:6881` when tracker
results are empty. HTTP tracker `peers6` compact records (BEP 7) are parsed and
tried in addition to IPv4 peers. IPv6 dialing depends on the host runtime's
`tcpConnect`/system resolver support.

DHT discovery here is an initial bootstrap query, not yet a complete iterative
Kademlia routing-table lookup: it does not walk returned `nodes` recursively,
maintain a routing table, or persist DHT state. UDP tracker responses currently
supply IPv4 compact peers; IPv6 compact peer parsing is available for HTTP
tracker `peers6` responses.


## Expanded peer discovery and connection handling

The CLI downloader tries all tracker URLs collected from `announce` and BEP 12 `announce-list`, merges duplicate compact peer records, and limits the retained set using the `maxPeers` argument passed to `btClientDownload`. It reports discovered, attempted, and successfully connected peers separately.

Peer TCP connections use `tcpConnectTimeout(host, port, timeoutMs)`. The CLI currently sets this to 5000 ms. The runtime supports the timeout in both the Go VM and native C runtime.

If tracker-discovered IPv4/IPv6 peers cannot be connected, TJ performs a bounded iterative BEP 5 lookup. It queries bootstrap routers, parses compact IPv4 node records from each `get_peers` response, and queries the returned nodes for further peers. The lookup is bounded by a query limit and a 64-node queue.

While a peer download is active, tracker announces are refreshed every 1200 event-loop ticks and newly discovered records are merged. The present CLI still uses one active peer session at a time; it does not yet schedule simultaneous sessions across all discovered peers.


The CLI accepts optional network settings after the destination:

```bash
./dist/bin/tj-torrent download FILE.torrent DESTINATION 8000 64
```

The example sets an 8-second TCP connect timeout and a 64-peer discovery cap. Defaults are 5000 ms and 32 peers. The CLI currently refreshes trackers every 1200 event-loop ticks and bounds iterative DHT lookup to 16 queries. It still uses a single active peer connection at a time.


## Multi-peer CLI coordinator update

The CLI now retains multiple connected peer sessions up to the `MAX_PEERS` argument. It polls each peer cooperatively and schedules block requests with a distinct peer index, allowing the block engine to distribute outstanding requests across connected peers. Tracker refreshes merge new IPv4 records and attempt connections to newly discovered peers while the download loop is active.

Compact IPv4 records are filtered before dialing: unspecified, multicast/reserved, and documentation ranges are rejected, while private and loopback addresses remain permitted for LAN testing. UDP announce response counters use the BEP 15 offsets for interval, leechers, and seeders. The DHT coordinator now attempts newly discovered values after tracker candidates.

A local two-peer CLI integration test verifies that both peer handshakes are established and the output file is SHA-1 verified under Stage 0 and Stage 2. Public Internet DHT traversal and real-world simultaneous multi-peer throughput have not been independently validated.

## Persistent peer sessions

`lib/bt_async.tj` now provides a persistent session layer on top of the
cooperative socket poller:

- `btPeerSessionCreate(peer)` initializes the receive buffer, queued frames,
  peer choke/interest state, bitfield flags, and keepalive counters.
- `btPeerSessionStep(peer, timeoutMs)` polls and drains currently available
  bytes without waiting for a complete peer-wire frame. It retains partial
  frames, decodes complete messages, applies state transitions, and sends a
  keepalive on its 2400-tick cadence. Socket poll/read and keepalive-send
  failures mark the session disconnected.
- `btPeerSessionStore(states, slot, peer)` and
  `btPeerSessionRestore(fd, states, slot)` persist and restore the full session
  state between client loop iterations, including receive buffers, queued
  frames, choke/interest flags, bitfield, and keepalive counters.
- `btPeerSessionClose(peer)` closes a live socket and clears its buffers.

The CLI coordinator now uses this state layer for tracker- and DHT-discovered
peers. It services every active peer each tick, schedules block requests only
for connected and unchoked peers, closes disconnected sockets, and reports the
current active-session count rather than counting sockets that have already
closed. Dead peer slots remain stable so outstanding block-request peer indexes
do not change while the download engine is running. Newly discovered peers can
replace lost capacity during tracker refreshes.

`tests/bittorrent_peer_session_integration.py` runs a local mock peer against
both compiler generations. It checks session state persistence across
restore, bitfield and interest updates, and keepalive delivery. This is a
cooperative event loop, not a background thread per peer; the application must
continue calling `btPeerSessionStep` to service sessions. Idle-timeout eviction
and public-swarm throughput testing remain separate follow-up work.

## Current implementation status

See [BITTORRENT_IMPLEMENTATION_STATUS.md](BITTORRENT_IMPLEMENTATION_STATUS.md) for the latest implemented behavior, validation results, and explicit limitations around inbound seeding and full BEP 52 v2 support.


### Uploading and bounded seeding

The CLI accepts an optional fifth argument, `SEED_SECONDS`, after the peer limit. For example:

```sh
./dist/bin/tj-torrent download example.torrent downloads/my-file 8000 64 300
```

After the download completes, the client keeps its established outbound peer sessions open for up to the requested number of seconds, advertises verified pieces, unchokes interested peers, and serves requests only from SHA-1-verified piece data. The current implementation does not open an inbound listening socket, so peers must connect through sessions initiated by TJ.
