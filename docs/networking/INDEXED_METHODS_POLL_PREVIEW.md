# Indexed string methods and polling preview

Changes against Networking & DHT Preview:
- Self-hosted LLVM type inference now recognizes split() as []string, enabling method calls on indexed split results and chaining. Canonical llvmgen and generated selfhost sources are synchronized.
- Legacy multi-socket event-loop helper drains buffered complete frames before reading, batches buffer copies, and polls idle sockets in bounded 5 ms rotating slices. This is not a native multi-fd poll or fully asynchronous connect/write implementation.

Linux verification for this update:
- Original stage-2 compiler reproduced undefined @tj_fn_ on inferred split result.
- Fresh stage-1 and stage-2 builds: indexed and chained string-method regression passes on stage 0, stage 1, stage 2 with forced GC.
- New idle-peer fairness and 130 buffered frame regression passes on stage 0 and stage 2 with GC enabled.
- Interface/trait conformance including five negative cases passes both stages.
- GC roots test: stage 0 1946 collections / 3388 final live bytes; stage 2 1977 / 3847, both pass.
- DHT fixture rebuild timed out; DHT changes from previous preview retained but not reverified in this update. Full bootstrap fixed-point check and full torrent client tests not rerun. macOS not tested.

Run after rebuilding from source and completing bootstrap:
```
python3 tests/indexed_string_methods_integration.py ./tjc ./tjc-stage2-rebuilt
TJ_PATH=. ./tjc build examples/bt_poll_fairness_test.tj -o /tmp/tj-poll0
TJ_PATH=. ./tjc-stage2-rebuilt build examples/bt_poll_fairness_test.tj -o /tmp/tj-poll2
python3 tests/bittorrent_poll_fairness_integration.py /tmp/tj-poll0 /tmp/tj-poll2
```
Remaining: native bytes transport, nonblocking connect/handshake/write, hybrid web seed scheduling, full DHT routing, PEX, stage-2 performance optimization.
