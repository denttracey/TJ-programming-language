# TJ BitTorrent implementation status

This note describes the current state of the BitTorrent work in this source tree. It deliberately distinguishes implemented paths from protocol features that are not complete yet.

## Implemented in this revision

- **Download-rate measurements:** monotonic-clock based current, average, and peak byte-per-second counters are exposed by `btDownloadProgress` and printed periodically by the CLI. Per-peer scheduling still uses its own smoothed peer-rate estimate.
- **Out-of-order disk writes:** fully SHA-1-verified single-file pieces are written at their final offsets with `writeFileHexAt`; the destination is extended to the torrent's logical length before each write. This avoids rewriting the entire completed prefix after every piece.
- **Logical preallocation:** the native runtime uses `ftruncate`, and the VM uses `File.Truncate`, to establish the destination length. Filesystems may implement this sparsely; this is not a guarantee of physical block reservation.
- **Uploading and bounded seeding:** a block can be served only from a fully verified piece. The downloader responds to valid requests on already-established outbound peer sessions, sends `unchoke` to interested peers when it has verified data, sends `have` announcements, and tracks uploaded bytes. The CLI accepts optional `SEED_SECONDS` and can retain those peer sessions after completion to serve verified pieces. Tracker announces carry current uploaded/downloaded/left counters.
- **DHT queue hygiene:** discovered nodes are marked seen when enqueued, and the bounded lookup queue avoids repeated node queries caused by duplicate compact-node records.
- **Hybrid metadata recognition:** torrents with `meta version = 2` and the v1 compatibility `pieces` field are identified as hybrid-v2 metadata and can use the v1 compatibility path. Pure-v2 file-tree torrents fail with an explicit unsupported message rather than being mistaken for malformed v1 metadata.
- **Connection/request management already present:** max-peer limits, tracker refresh, retry of known peers, request expiry/release, rarest-first scheduling, endgame duplicates, and adaptive per-peer request windows remain in place.

## Not complete yet

- **Inbound connections / standalone seed service:** there is not yet a TCP listen/accept service. The seeding window serves peers on connections initiated by the downloader; it does not accept unsolicited inbound peer connections, and a standalone seed-only listener is not yet implemented.
- **Full BEP 52 v2:** pure-v2 file-tree traversal, SHA-256 Merkle piece verification, piece-layer validation, v2 info-hash handshake support, and complete hybrid v2 verification are not implemented. Hybrid torrents currently use their v1 compatibility representation.
- **Multi-file random-access writes:** multi-file torrents still flush a file when all required data for that file is available; the new offset-write path currently covers single-file torrents.
- **Physical disk reservation:** logical file sizing is implemented; platform-specific physical preallocation is not.

## Validation performed for this revision

- `go test ./...` passed.
- The Stage 0 to Stage 1 to Stage 2 bootstrap and self-hosted CLI compatibility checks passed.
- Random-access write and BitTorrent download-engine tests passed with both Stage 0 and rebuilt Stage 2 compilers.
- Existing rarest-first/endgame/resume, block validation, peer release, and network helper tests passed.
- Local mock-tracker / two-peer end-to-end downloads passed with both Stage 0 and rebuilt Stage 2 clients. The downloaded test payload was verified byte-for-byte and against its SHA-1 piece hash.
- A separate local peer integration test verified that both Stage 0 and Stage 2 advertise a verified piece, unchoke an interested peer, upload the requested block, and continue serving it during the post-completion seeding window.
- Local UDP tracker, HTTP tracker, and DHT integration tests passed with Stage 0 and Stage 2.
- Local HTTPS tracker TLS verification tests passed with Stage 0 and Stage 2.
- The aggregate `scripts/test/test-bittorrent-network.sh` run exceeded the 300-second execution limit after the peer-event-order tests. Its remaining CLI, HTTPS, and tracker/DHT integration checks were run separately and passed.

A public Internet torrent download was not completed in this build environment; outbound retrieval of the official Debian test torrent was unavailable. The end-to-end download result above is from controlled local mock peers, not a public swarm.
