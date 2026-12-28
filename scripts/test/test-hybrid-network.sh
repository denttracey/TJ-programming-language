#!/usr/bin/env sh
# Build and exercise both native compiler stages with the unified scheduler.
# Run sh selfhost/bootstrap.sh first. The resulting torrent clients remain
# in the source root for subsequent public-swarm tests.
set -eu
cd "$(dirname "$0")/../.."
compile_checked() (
    python3 tests/run_bounded.py --compiler --timeout "${TJ_COMPILE_TIMEOUT:-300}" -- "$@"
)
export TJ_PATH=.
unset TJ_DISABLE_GC TJ_GC_STATUS TJ_GC_TRACE TJ_GC_STRESS_EVERY TJ_GC_MIN_BYTES
export TJ_REQUIRE_GC=1
if [ ! -x ./tjc ] || [ ! -x ./tjc-stage2-rebuilt ]; then
    echo 'Run sh selfhost/bootstrap.sh first.' >&2
    exit 1
fi
TMPBASE=$(mktemp -d "${TMPDIR:-/tmp}/tj-hybrid-network.XXXXXX")
trap 'rm -rf "$TMPBASE"' EXIT HUP INT TERM
# Compiler-specific GC tuning is automatic. Stress settings belong only to tests.
compile_checked ./tjc build examples/bt_http_async_batch_test.tj -o "$TMPBASE/http0"
compile_checked ./tjc-stage2-rebuilt build examples/bt_http_async_batch_test.tj -o "$TMPBASE/http2"
python3 tests/bittorrent_async_http_integration.py "$TMPBASE/http0" "$TMPBASE/http2"
if [ -z "${TJ_TEST_CLIENT0:-}" ] && [ -z "${TJ_TEST_CLIENT2:-}" ]; then
    compile_checked ./tjc build examples/tj-torrent.tj -o tj-torrent
    compile_checked ./tjc-stage2-rebuilt build examples/tj-torrent.tj -o tj-torrent-stage2
    TJ_TEST_CLIENT0=./tj-torrent
    TJ_TEST_CLIENT2=./tj-torrent-stage2
fi
[ -n "${TJ_TEST_CLIENT0:-}" ] && [ -n "${TJ_TEST_CLIENT2:-}" ] && [ -x "$TJ_TEST_CLIENT0" ] && [ -x "$TJ_TEST_CLIENT2" ] || { echo 'Invalid client pair' >&2; exit 2; }
python3 tests/bittorrent_discovery_pex_integration.py "$TJ_TEST_CLIENT0" "$TJ_TEST_CLIENT2"
python3 tests/bittorrent_hybrid_integration.py "$TJ_TEST_CLIENT0" "$TJ_TEST_CLIENT2"
python3 tests/bittorrent_multipiece_integration.py "$TJ_TEST_CLIENT0" "$TJ_TEST_CLIENT2"
python3 tests/bittorrent_webseed_integration.py "$TJ_TEST_CLIENT0" "$TJ_TEST_CLIENT2"
python3 tests/bittorrent_multifile_webseed_integration.py "$TJ_TEST_CLIENT0" "$TJ_TEST_CLIENT2"
python3 tests/bittorrent_large_webseed_integration.py --mib "${TJ_WEBSEED_TEST_MIB:-128}" "$TJ_TEST_CLIENT0" "$TJ_TEST_CLIENT2"
printf '%s\n' 'TJ asynchronous HTTP and shared peer/web-seed scheduler: PASS'
