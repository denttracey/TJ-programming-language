#!/bin/sh
# Exercise the expanded backend even in tests that sanitize TJ_* variables.
# Explicit per-test overrides (including reference-mode ablations) win.
set -eu
cd "$(dirname "$0")/../.."
[ "$#" -eq 2 ] || { echo 'Usage: sh scripts/test/expanded-nightly.sh GO_COMPILER NATIVE_COMPILER' >&2; exit 2; }
seed=$(cd "$(dirname "$1")" && pwd)/$(basename "$1")
native=$(cd "$(dirname "$2")" && pwd)/$(basename "$2")
[ -x "$seed" ] && [ -x "$native" ]
work=$(mktemp -d "${TMPDIR:-/tmp}/tj-expanded-nightly.XXXXXX")
trap 'rm -rf "$work"' EXIT HUP INT TERM
# Some legacy diagnostics distinguish the native compiler by its filename.
# Keep those names distinct; do not disguise the seed as Stage 2.
python3 - "$work" "$seed" "$native" <<'PY'
import pathlib,shlex,sys
work=pathlib.Path(sys.argv[1])
for name,exe in zip(('tjc-go-expanded','tjc-stage2-expanded'),sys.argv[2:]):
    p=work/name
    p.write_text('#!/bin/sh\nif [ "${TJ_COMPILER_EXTENDED_TYPED+x}" != x ]; then export TJ_COMPILER_EXTENDED_TYPED=1; fi\nexec '+shlex.quote(exe)+' "$@"\n')
    p.chmod(0o755)
PY
printf '%s\n' 'EXPANDED NIGHTLY: expanded lowering is the default for both compilers; explicit test overrides are preserved'
sh test.sh nightly "$work/tjc-go-expanded" "$work/tjc-stage2-expanded"
