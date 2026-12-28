#!/usr/bin/env sh
set -eu
cd "$(dirname "$0")/../.."

go build -o tjc ./cmd/tjc
TJ_PATH=. ./tjc build examples/tj-torrent.tj -o tj-torrent

# Run the focused local tests for random-access storage and verified uploads.
TJ_PATH=. ./tjc build examples/file_random_access_test.tj -o /tmp/tj-random-access-test
/tmp/tj-random-access-test
TJ_PATH=. ./tjc build examples/bt_download_engine_test.tj -o /tmp/tj-download-engine-test
/tmp/tj-download-engine-test
