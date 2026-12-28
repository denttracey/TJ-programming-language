#!/bin/sh
# Historical entry point: explicit -O3 includes the escape-summary pass.
exec sh "$(dirname "$0")/bootstrap.sh" -O3
