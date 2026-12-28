#!/usr/bin/env sh
# Build and exercise BitTorrent tracker/DHT helpers with both TJ compilers.
set -eu
cd "$(dirname "$0")/../.."
export TJ_BUILD_SCRIPTS_ROOT="$PWD"
TMPBASE=$(mktemp -d "${TMPDIR:-/tmp}/tj-bt-network.XXXXXX")
trap 'rm -rf "$TMPBASE"' EXIT HUP INT TERM

go build -o tjc ./cmd/tjc
go test ./...
sh selfhost/bootstrap.sh

TJ_PATH=. ./tjc build examples/bt_peer_connection_test.tj -o "$TMPBASE/peerconn0"
TJ_PATH=. ./tjc-stage2-rebuilt build examples/bt_peer_connection_test.tj -o "$TMPBASE/peerconn2"
python3 tests/bittorrent_peer_connection_integration.py "$TMPBASE/peerconn0" "$TMPBASE/peerconn2"

TJ_PATH=. ./tjc build examples/bt_peer_manager_test.tj -o "$TMPBASE/peer0"
TJ_PATH=. ./tjc-stage2-rebuilt build examples/bt_peer_manager_test.tj -o "$TMPBASE/peer2"
"$TMPBASE/peer0"
"$TMPBASE/peer2"

TJ_PATH=. ./tjc run examples/bt_download_have_all_test.tj
TJ_PATH=. ./tjc-stage2-rebuilt run examples/bt_download_have_all_test.tj

TJ_PATH=. ./tjc run examples/bt_advanced_scheduling_test.tj
TJ_PATH=. ./tjc-stage2-rebuilt run examples/bt_advanced_scheduling_test.tj

TJ_PATH=. ./tjc build examples/bt_download_engine_test.tj -o "$TMPBASE/download0"
TJ_PATH=. ./tjc-stage2-rebuilt build examples/bt_download_engine_test.tj -o "$TMPBASE/download2"
"$TMPBASE/download0"
"$TMPBASE/download2"

TJ_PATH=. ./tjc build examples/bt_download_peer_release_test.tj -o "$TMPBASE/download-release0"
TJ_PATH=. ./tjc-stage2-rebuilt build examples/bt_download_peer_release_test.tj -o "$TMPBASE/download-release2"
"$TMPBASE/download-release0"
"$TMPBASE/download-release2"

TJ_PATH=. ./tjc build examples/bt_download_peer_test.tj -o "$TMPBASE/download-peer0"
TJ_PATH=. ./tjc-stage2-rebuilt build examples/bt_download_peer_test.tj -o "$TMPBASE/download-peer2"
python3 tests/bittorrent_block_download_integration.py "$TMPBASE/download-peer0" "$TMPBASE/download-peer2"

TJ_PATH=. ./tjc build examples/bt_multifile_resume_test.tj -o "$TMPBASE/multifile0"
TJ_PATH=. ./tjc-stage2-rebuilt build examples/bt_multifile_resume_test.tj -o "$TMPBASE/multifile2"
"$TMPBASE/multifile0"
"$TMPBASE/multifile2"

TJ_PATH=. ./tjc build examples/bt_async_event_loop_test.tj -o "$TMPBASE/async0"
TJ_PATH=. ./tjc-stage2-rebuilt build examples/bt_async_event_loop_test.tj -o "$TMPBASE/async2"
python3 tests/bittorrent_async_event_loop_integration.py "$TMPBASE/async0" "$TMPBASE/async2"

TJ_PATH=. ./tjc build examples/bt_peer_session_test.tj -o "$TMPBASE/session0"
TJ_PATH=. ./tjc-stage2-rebuilt build examples/bt_peer_session_test.tj -o "$TMPBASE/session2"
python3 tests/bittorrent_peer_session_integration.py "$TMPBASE/session0" "$TMPBASE/session2"

TJ_PATH=. ./tjc build examples/bt_peer_event_order_test.tj -o "$TMPBASE/event-order0"
TJ_PATH=. ./tjc-stage2-rebuilt build examples/bt_peer_event_order_test.tj -o "$TMPBASE/event-order2"
python3 tests/bittorrent_peer_event_order_integration.py "$TMPBASE/event-order0" "$TMPBASE/event-order2"

TJ_PATH=. ./tjc build examples/tj-torrent.tj -o "$TMPBASE/tj-torrent0"
TJ_PATH=. ./tjc-stage2-rebuilt build examples/tj-torrent.tj -o "$TMPBASE/tj-torrent2"
python3 tests/bittorrent_cli_integration.py "$TMPBASE/tj-torrent0" "$TMPBASE/tj-torrent2"
python3 tests/bittorrent_webseed_integration.py "$TMPBASE/tj-torrent0" "$TMPBASE/tj-torrent2"
python3 tests/bittorrent_hybrid_integration.py "$TMPBASE/tj-torrent0" "$TMPBASE/tj-torrent2"
TJ_PATH=. ./tjc build examples/bt_http_async_batch_test.tj -o "$TMPBASE/http-batch0"
TJ_PATH=. ./tjc-stage2-rebuilt build examples/bt_http_async_batch_test.tj -o "$TMPBASE/http-batch2"
python3 tests/bittorrent_async_http_integration.py "$TMPBASE/http-batch0" "$TMPBASE/http-batch2"
TJ_PATH=. ./tjc build examples/bt_dual_stack_test.tj -o "$TMPBASE/dual0"
TJ_PATH=. ./tjc-stage2-rebuilt build examples/bt_dual_stack_test.tj -o "$TMPBASE/dual2"
python3 tests/bittorrent_dual_stack.py "$TMPBASE/dual0" "$TMPBASE/dual2"
python3 tests/bittorrent_upload_integration.py "$TMPBASE/tj-torrent0"
python3 tests/bittorrent_upload_integration.py "$TMPBASE/tj-torrent2"
python3 tests/https_tracker_integration.py ./tjc ./tjc-stage2-rebuilt

TJ_PATH=. ./tjc build examples/bt_network_test.tj -o "$TMPBASE/net0"
TJ_PATH=. ./tjc-stage2-rebuilt build examples/bt_network_test.tj -o "$TMPBASE/net2"
"$TMPBASE/net0"
"$TMPBASE/net2"

for kind in udp_tracker http_tracker dht; do
    TJ_PATH=. ./tjc build "examples/bt_${kind}_test.tj" -o "$TMPBASE/${kind}0"
    TJ_PATH=. ./tjc-stage2-rebuilt build "examples/bt_${kind}_test.tj" -o "$TMPBASE/${kind}2"
done

python3 tests/bittorrent_network_integration.py \
    "$TMPBASE/net0" "$TMPBASE/udp_tracker0" "$TMPBASE/http_tracker0" "$TMPBASE/dht0" \
    "$TMPBASE/net2" "$TMPBASE/udp_tracker2" "$TMPBASE/http_tracker2" "$TMPBASE/dht2"
