#!/bin/sh
set -eu
[ "$#" -eq 2 ] || exit 2
# On macOS, the linker emits varying UUIDs and code-signature blobs. The
# signature size also changes __LINKEDIT and LC_CODE_SIGNATURE metadata. Remove
# only those nondeterministic fields/blob; compare all remaining bytes strictly.
if [ "$(uname -s)" = "Darwin" ]; then
  command -v python3 >/dev/null 2>&1 || { echo "python3 is required for the macOS binary comparison" >&2; exit 1; }
  python3 - "$1" "$2" <<'PY'
import struct, sys

LC_SEGMENT_64 = 0x19
LC_UUID = 0x1B
LC_CODE_SIGNATURE = 0x1D


def normalized(path):
    data = bytearray(open(path, "rb").read())
    if data[:4] != b"\xcf\xfa\xed\xfe":
        raise SystemExit(f"{path}: expected 64-bit little-endian Mach-O")
    ncmds, sizeofcmds = struct.unpack_from("<II", data, 16)
    commands_end = 32 + sizeofcmds
    if commands_end > len(data):
        raise SystemExit(f"{path}: invalid load-command region")

    offset = 32
    sig_range = None
    for _ in range(ncmds):
        if offset + 8 > commands_end:
            raise SystemExit(f"{path}: truncated load command")
        cmd, cmdsize = struct.unpack_from("<II", data, offset)
        if cmdsize < 8 or offset + cmdsize > commands_end:
            raise SystemExit(f"{path}: invalid load-command size")

        if cmd == LC_UUID:
            if cmdsize < 24:
                raise SystemExit(f"{path}: short LC_UUID")
            data[offset + 8:offset + 24] = bytes(16)
        elif cmd == LC_CODE_SIGNATURE:
            if cmdsize < 16 or sig_range is not None:
                raise SystemExit(f"{path}: invalid/multiple code-signature commands")
            dataoff, datasize = struct.unpack_from("<II", data, offset + 8)
            if dataoff + datasize > len(data):
                raise SystemExit(f"{path}: signature range outside file")
            sig_range = (dataoff, datasize)
            # Normalize signature size metadata; preserve the signature offset.
            struct.pack_into("<I", data, offset + 12, 0)
        elif cmd == LC_SEGMENT_64:
            if cmdsize < 72:
                raise SystemExit(f"{path}: short LC_SEGMENT_64")
            segname = bytes(data[offset + 8:offset + 24].split(b"\0", 1)[0])
            if segname == b"__LINKEDIT":
                # Its filesize includes the variable-size code signature.
                struct.pack_into("<Q", data, offset + 48, 0)
        offset += cmdsize


    if offset != commands_end:
        raise SystemExit(f"{path}: load-command sizes do not match header")
    if sig_range is None:
        raise SystemExit(f"{path}: no LC_CODE_SIGNATURE found")
    start, size = sig_range
    # Remove the signature payload so differing signature lengths do not affect
    # comparison; bytes outside the signature payload remain strictly checked.
    return bytes(data[:start]) + bytes(data[start + size:])



first, second = map(normalized, sys.argv[1:])
if first != second:
    raise SystemExit("stage-2 binaries differ beyond Mach-O UUID/signature metadata")
print("Stage-2 binaries match (Mach-O UUID/signature metadata normalized)")
PY
else
  cmp "$1" "$2"
  printf '%s\n' "Stage-2 binaries match (byte-for-byte)"
fi

