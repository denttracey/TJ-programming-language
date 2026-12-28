#!/usr/bin/env sh
# Independent legacy and new regression groups; requires bootstrapped compilers.
set -eu
cd "$(dirname "$0")/../.."
compile_checked() (
    python3 tests/run_bounded.py --compiler --timeout "${TJ_COMPILE_TIMEOUT:-300}" -- "$@"
)
export TJ_PATH=.
unset TJ_DISABLE_GC TJ_GC_STATUS TJ_GC_TRACE TJ_GC_STRESS_EVERY TJ_GC_MIN_BYTES
export TJ_REQUIRE_GC=1
compiler0=${TJ_REGRESSION_COMPILER0:-./tjc}
compiler2=${TJ_REGRESSION_COMPILER2:-./tjc-stage2-rebuilt}
if [ ! -x "$compiler0" ] || [ ! -x "$compiler2" ]; then
    echo 'Bootstrap first: sh selfhost/bootstrap.sh' >&2
    exit 1
fi
if [ "${1:-all}" = all ]; then
    # Reuse one fresh client pair across all integration groups. This avoids
    # repeatedly compiling the large self-hosted program on constrained hosts.
    if [ -z "${TJ_TEST_CLIENT0:-}" ] && [ -z "${TJ_TEST_CLIENT2:-}" ]; then
        client_dir=$(mktemp -d "${TMPDIR:-/tmp}/tj-regression-clients.XXXXXX")
        trap 'rm -rf "$client_dir"' EXIT HUP INT TERM
        compile_checked "$compiler0" build examples/tj-torrent.tj -o "$client_dir/client0"
        compile_checked "$compiler2" build examples/tj-torrent.tj -o "$client_dir/client2"
        export TJ_TEST_CLIENT0="$client_dir/client0" TJ_TEST_CLIENT2="$client_dir/client2"
    elif [ -z "${TJ_TEST_CLIENT0:-}" ] || [ -z "${TJ_TEST_CLIENT2:-}" ]; then
        echo 'Specify both TJ_TEST_CLIENT0 and TJ_TEST_CLIENT2' >&2; exit 2
    fi
    failures=""
    for group in protocol manager engine validation release scheduling multifile-resume multifile-disk connection session event-order async-event handshake poll nonblocking block-download async-http tracker-timeout dual-stack trackers https cache routing expiration maintenance managed clients cli-transfer connection-pool uploads multipiece webseed multifile-webseed hybrid discovery-pex large native-io sha1; do
        if ! sh scripts/test/test-network-regression.sh "$group"; then
            failures="$failures $group"
        fi
    done
    if [ -n "$failures" ]; then
        echo "TJ complete network regression: FAIL ($failures)" >&2
        exit 1
    fi
    echo "TJ complete network regression: PASS"
    exit 0
fi
TMPBASE=$(mktemp -d "${TMPDIR:-/tmp}/tj-legacy.XXXXXX")
trap 'rm -rf "$TMPBASE"' EXIT HUP INT TERM
compile_pair() {
    compile_checked "$compiler0" build "examples/$1.tj" -o "$TMPBASE/$1-0"
    compile_checked "$compiler2" build "examples/$1.tj" -o "$TMPBASE/$1-2"
}
run_pair() {
    compile_pair "$1"
    "$TMPBASE/$1-0"
    "$TMPBASE/$1-2"
}
fixture() {
    compile_pair "$1"
    python3 "tests/$2.py" "$TMPBASE/$1-0" "$TMPBASE/$1-2"
}
clients() {
    if [ -n "${TJ_TEST_CLIENT0:-}" ] && [ -n "${TJ_TEST_CLIENT2:-}" ]; then
        c0=$TJ_TEST_CLIENT0; c2=$TJ_TEST_CLIENT2
        test -x "$c0" && test -x "$c2"
    else
        compile_pair tj-torrent
        c0="$TMPBASE/tj-torrent-0"; c2="$TMPBASE/tj-torrent-2"
    fi
}
case "$1" in
 protocol) run_pair bt_protocol_test; run_pair bt_buffered_frames_test;;
 manager) run_pair bt_peer_manager_test;;
 engine) run_pair bt_download_engine_test; run_pair bt_download_have_all_test;;
 validation) run_pair bt_download_validation_test;;
 release) run_pair bt_download_peer_release_test;;
 scheduling) run_pair bt_advanced_scheduling_test;;
 multifile-resume) run_pair bt_multifile_resume_test;;
 multifile-disk) compile_pair bt_multifile_disk_binary_test; "$TMPBASE/bt_multifile_disk_binary_test-0" "$TMPBASE/files0"; "$TMPBASE/bt_multifile_disk_binary_test-2" "$TMPBASE/files2";;
 connection) fixture bt_peer_connection_test bittorrent_peer_connection_integration;;
 session) fixture bt_peer_session_test bittorrent_peer_session_integration;;
 event-order) fixture bt_peer_event_order_test bittorrent_peer_event_order_integration;;
 async-event) fixture bt_async_event_loop_test bittorrent_async_event_loop_integration;;
 handshake) fixture bt_handshake_fairness_test bittorrent_handshake_fairness_integration;;
 poll) fixture bt_poll_fairness_test bittorrent_poll_fairness_integration;;
 nonblocking) fixture bt_nonblocking_transport_test nonblocking_tcp_integration;;
 block-download) fixture bt_download_peer_test bittorrent_block_download_integration;;
 async-http) fixture bt_http_async_batch_test bittorrent_async_http_integration;;
 tracker-timeout) fixture bt_tracker_timeout_test bittorrent_tracker_timeout;;
 dual-stack) fixture bt_dual_stack_test bittorrent_dual_stack;;
 trackers) for p in bt_network_test bt_udp_tracker_test bt_http_tracker_test bt_dht_test; do compile_pair "$p"; done
    python3 tests/bittorrent_network_integration.py "$TMPBASE/bt_network_test-0" "$TMPBASE/bt_udp_tracker_test-0" "$TMPBASE/bt_http_tracker_test-0" "$TMPBASE/bt_dht_test-0" "$TMPBASE/bt_network_test-2" "$TMPBASE/bt_udp_tracker_test-2" "$TMPBASE/bt_http_tracker_test-2" "$TMPBASE/bt_dht_test-2";;
 https) python3 tests/https_tracker_integration.py "$compiler0" "$compiler2";;
 cache) fixture bt_dht_cache_test bittorrent_dht_cache_integration;;
 routing) fixture bt_dht_routing_test bittorrent_dht_routing_integration;;
 expiration) compile_pair bt_dht_expiration_test; "$TMPBASE/bt_dht_expiration_test-0" "$TMPBASE/exp0.cache"; "$TMPBASE/bt_dht_expiration_test-2" "$TMPBASE/exp2.cache";;
 maintenance) fixture bt_dht_maintenance_test bittorrent_dht_maintenance_integration;;
 managed) fixture bt_net_managed_test native_net_managed_integration;;
 clients) clients; echo "Torrent clients compiled: PASS";;
 cli-transfer) clients; python3 tests/bittorrent_cli_integration.py "$c0" "$c2";;
 connection-pool) clients; python3 tests/bittorrent_connection_pool_integration.py "$c0" "$c2";;
 uploads) clients; python3 tests/bittorrent_upload_integration.py "$c0"; python3 tests/bittorrent_upload_integration.py "$c2";;
 multipiece) clients; python3 tests/bittorrent_multipiece_integration.py "$c0" "$c2";;
 webseed) clients; python3 tests/bittorrent_webseed_integration.py "$c0" "$c2";;
 multifile-webseed) clients; python3 tests/bittorrent_multifile_webseed_integration.py "$c0" "$c2";;
 hybrid) clients; python3 tests/bittorrent_hybrid_integration.py "$c0" "$c2";;
 discovery-pex) clients; python3 tests/bittorrent_discovery_pex_integration.py "$c0" "$c2";;
 large) clients; python3 tests/bittorrent_large_webseed_integration.py --mib "${TJ_WEBSEED_TEST_MIB:-128}" "$c0" "$c2";;
 native-io) fixture native_binary_io_test native_binary_io_integration;;
 sha1) python3 tests/native_sha1_vectors.py "$compiler0" "$compiler2";;
 *) echo "Unknown regression group: $1" >&2; exit 2;;
esac
printf '%s\n' "Network regression group $1: PASS"
