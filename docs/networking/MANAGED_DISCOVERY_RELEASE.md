# TJ managed networking and asynchronous discovery — development release

## What changed

The native discovery jobs directly borrow immutable managed request buffers and write normal-sized results into exclusive managed atomic reply buffers. The native GC traces three registered roots per active job: host, request payload and reply buffer. The worker publishes the result under the job mutex and releases its roots only after it stops using the buffers. The owner adopts the completed managed reply as a TJ string without copying the contents. Large HTTP responses use a bounded unmanaged fallback (4 MiB raw response maximum). There are at most 16 outstanding jobs. Managed allocation/free, arbitrary mutable object access and GC remain on the owner thread; this is not a general concurrent mutator GC. Cancellation retains live roots until the worker actually finishes. System DNS and blocking library operations can outlive the logical cancellation deadline.

Network job kinds: 0 = UDP exchange, 1 = HTTP request, 2 = BEP 15 UDP tracker connect+announce on one connected socket. Kind 2 takes a hex-encoded 16-byte connect request followed by a 98-byte announce template. The worker substitutes the returned connection ID, validates transaction IDs and minimum response sizes, ignores unrelated replies and sends the announce using the same socket. IPv4 and IPv6 supported. Go VM implements the same protocol using Go's memory management.

The torrent client retains the adaptive scheduler, native binary data, persistent IPv4/IPv6 DHT identity and contacts, contact expiration, distance ranking, bounded replacement candidates, two-probe eviction, stale bucket refreshing, BEP 10/11 peer exchange, and private-torrent discovery restrictions. The bounded routing maintenance is not a claim of exhaustive BEP 5/32 interoperability or of a full always-on DHT serving node. Public tracker interoperability and macOS validation of this release remain to be tested. Multi-file HTTP web seeds remain pending.

## Verification on Linux

See `verification/` for actual logs. `final-bootstrap.log` and `final-cli.txt` record execution-window interruptions. A split rebuild (emit IR then clang -O3) produced byte-for-byte identical stage-2 compiler binaries; CLI compatibility passed. A full final conformance sweep did not finish in the execution window; `optimized-bootstrap.log` is the preceding completed bootstrap before this turn's native worker modifications. Full torrent client IR was emitted from the final TJ source and linked to the final runtime. Native GC roots, bytearray, interfaces/traits, managed network-job stress, PEX and private torrent, IPv4/IPv6 source-port-bound UDP tracker, stalled HTTP/UDP/DHT concurrency, routing maintenance, hybrid transfer, peer-only transfer, web seed integrity/recovery, and controlled 128 MiB benchmarks were exercised. The stage-2 optimized and unoptimized benchmark binaries came from the same generated IR. Go UDP tests passed with Go's race detector; that is not a native C race-detector result.

## Mac testing

Extract into a clean directory (do not overwrite your verified adaptive backup). Rebuild all compiler executables for the host architecture:

```sh
cd ~/Desktop/tj-src
unset TJ_DISABLE_GC TJ_REQUIRE_GC TJ_GC_STATUS TJ_GC_TRACE TJ_GC_STRESS_EVERY TJ_GC_MIN_BYTES
TJ_GC_MIN_BYTES=268435456 sh selfhost/bootstrap.sh
sh scripts/test/test-native-gc.sh
sh scripts/test/test-native-bytearray.sh
python3 tests/interfaces_traits_integration.py ./tjc ./tjc-stage2-rebuilt
sh scripts/test/test-discovery.sh
sh scripts/test/test-hybrid-network.sh
```

The larger GC threshold is for compiler invocations, not torrent client runs. The test scripts leave `tj-torrent` and `tj-torrent-stage2` in the source root. Test fixtures use local IPv4/IPv6 loopback; do not need public swarms. The archive excludes root-level generated Linux compiler/torrent binaries; existing bundled distribution files are retained, not regenerated in this release. Always bootstrap from the source on your Mac.
