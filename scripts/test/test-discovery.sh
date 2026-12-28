#!/usr/bin/env sh
# Verify native managed worker roots, asynchronous discovery and PEX on both
# compilers. Run sh selfhost/bootstrap.sh first.
set -eu
cd "$(dirname "$0")/../.."
export TJ_PATH=.
unset TJ_DISABLE_GC TJ_GC_STATUS TJ_GC_TRACE TJ_GC_STRESS_EVERY TJ_GC_MIN_BYTES
export TJ_REQUIRE_GC=1
if [ ! -x ./tjc ] || [ ! -x ./tjc-stage2-rebuilt ]; then
    echo 'Bootstrap both compilers first.' >&2; exit 1
fi
TMPBASE=$(mktemp -d "${TMPDIR:-/tmp}/tj-discovery.XXXXXX")
trap 'rm -rf "$TMPBASE"' EXIT HUP INT TERM
compile_pair() {
    ./tjc build "examples/$1.tj" -o "$TMPBASE/$2-0"
    ./tjc-stage2-rebuilt build "examples/$1.tj" -o "$TMPBASE/$2-2"
}
compile_pair bt_net_managed_test managed
python3 tests/native_net_managed_integration.py "$TMPBASE/managed-0" "$TMPBASE/managed-2"
compile_pair bt_dht_cache_test cache
python3 tests/bittorrent_dht_cache_integration.py "$TMPBASE/cache-0" "$TMPBASE/cache-2"
compile_pair bt_dht_routing_test routing
python3 tests/bittorrent_dht_routing_integration.py "$TMPBASE/routing-0" "$TMPBASE/routing-2"
compile_pair bt_dht_expiration_test expiration
"$TMPBASE/expiration-0" "$TMPBASE/expire0.cache"
"$TMPBASE/expiration-2" "$TMPBASE/expire2.cache"
compile_pair bt_dht_maintenance_test maintenance
python3 tests/bittorrent_dht_maintenance_integration.py "$TMPBASE/maintenance-0" "$TMPBASE/maintenance-2"
compile_pair tj-torrent torrent
cp "$TMPBASE/torrent-0" tj-torrent
cp "$TMPBASE/torrent-2" tj-torrent-stage2
python3 tests/bittorrent_discovery_pex_integration.py ./tj-torrent ./tj-torrent-stage2
go test -race ./internal/tj -run TestVMUDPTrackerSameSocket
printf '%s\n' 'TJ managed networking, DHT cache, PEX and asynchronous discovery: PASS'
