#!/bin/sh
# Native linker shared by the self-hosted compiler and GUI builds in stage 0.
set -eu
# The installation and absolute PATH entries must be trusted by the caller.
case ${PATH:-} in ''|:*|*:|*::* ) echo 'native toolchain requires nonempty absolute PATH entries' >&2; exit 2;; esac
remaining=$PATH
while :; do
    entry=${remaining%%:*}
    case "$entry" in /*) ;; *) echo 'native toolchain PATH contains a relative entry' >&2; exit 2;; esac
    case "$remaining" in *:*) remaining=${remaining#*:};; *) break;; esac
done
# Explicit cache and temporary locations carry caller trust.
for configured in "${TJ_CACHE_DIR:-}" "${XDG_CACHE_HOME:-}" "${TMPDIR:-}"; do
    case "$configured" in ''|/*) ;; *) echo 'native toolchain location must be absolute' >&2; exit 2;; esac
done
[ "$#" = 4 ] || { echo 'usage: link-native.sh runtime.c input.ll output -O0|-O1|-O2|-O3' >&2; exit 2; }
rt=$1; ir=$2; output=$3; opt=$4
case "$opt" in -O0|-O1|-O2|-O3|-Os) ;; *) exit 2;; esac
root=$(CDPATH= cd -- "$(dirname "$0")/../.." && pwd -P)
gui=0
compiler_cache=0
# Optional cross-module LLVM optimization. Keep ordinary builds unchanged;
# cached bitcode must never alias ordinary object-cache entries.
packed_profile=${TJ_NATIVE_PACKED_PROFILE:-1}
case "$packed_profile" in 0|1) ;; *) echo 'TJ_NATIVE_PACKED_PROFILE must be 0 or 1' >&2; exit 2;; esac
lto=${TJ_NATIVE_LTO:-0}
case "$lto" in 0|1) ;; *) echo 'TJ_NATIVE_LTO must be 0 or 1' >&2; exit 2;; esac
ltoflag=''
ldflag=''
if [ "$lto" = 1 ]; then
    ltoflag=-flto
    if [ "$(uname -s)" = Linux ]; then
        command -v ld.lld >/dev/null 2>&1 || { echo 'TJ_NATIVE_LTO=1 requires ld.lld on Linux' >&2; exit 2; }
        ldflag=-fuse-ld=lld
    fi
fi
if grep -Eq 'call void @tj_compiler_parallel_enable\(' "$ir"; then compiler_cache=1; fi
if grep -Eq 'call ptr @tj_gui_' "$ir"; then gui=1; fi
case $(uname -s) in Darwin) cachebase="${HOME:-/tmp}/Library/Caches"; stripflag=-Wl,-dead_strip;; *) cachebase="${XDG_CACHE_HOME:-${HOME:-/tmp}/.cache}"; stripflag=-Wl,--gc-sections;; esac
# Private owner-controlled cache namespace. Existing v1 entries are ignored.
umask 077
cache_root="${TJ_CACHE_DIR:-$cachebase/tj/objects}"
cache="$cache_root/selfhost-v2"
mkdir -p "$cache_root"
# The root and ancestor locations are trusted caller configuration. Reject
# symlinked, foreign-owned or group/world-writable cache directories/files.
case $(uname -s) in
    Darwin) owner_mode(){ stat -f '%u %Lp %l' "$1"; };;
    Linux) owner_mode(){ stat -c '%u %a %h' "$1"; };;
    *) echo 'unsupported native cache platform' >&2; exit 2;;
esac
trusted_cache() {
    [ ! -L "$1" ] || return 1
    if [ "$2" = directory ]; then [ -d "$1" ] || return 1; else [ -f "$1" ] || return 1; fi
    kind=$2
    set -- $(owner_mode "$1")
    [ "$1" = "$(id -u)" ] && [ $((0$2 & 022)) -eq 0 ] && { [ "$kind" = directory ] || [ "$3" = 1 ]; }
}
trusted_cache "$cache_root" directory || { echo 'unsafe native object cache root' >&2; exit 2; }
mkdir -p "$cache"
trusted_cache "$cache" directory || { echo 'unsafe native object cache directory' >&2; exit 2; }
if command -v sha256sum >/dev/null 2>&1; then hash(){ sha256sum | awk '{print $1}'; }; else hash(){ shasum -a 256 | awk '{print $1}'; }; fi
key=$({ printf '%s\n' "$opt" "$gui" "$compiler_cache" "$packed_profile" "$lto" "$(uname -s)-$(uname -m)" 'tj-runtime-v2' "${SDKROOT:-}" "${DEVELOPER_DIR:-}" "${MACOSX_DEPLOYMENT_TARGET:-}"; clang --version; cat "$rt"; } | hash)
index="$cache/$key.index"
work=$(mktemp -d "$cache/.build.XXXXXX")
output_work=''
trap 'rm -rf "$work"; if [ -n "$output_work" ]; then rm -rf "$output_work"; fi' EXIT
trap 'exit 1' HUP INT TERM
# Corrupt or partly evicted entries are cache misses: drop the index and
# rebuild. Unsafe files (symlinks, foreign owners, loose permissions) abort.
if [ -e "$index" ] || [ -L "$index" ]; then
    trusted_cache "$index" file || { echo 'unsafe native object cache index' >&2; exit 2; }
    stale=0
    digest=$(cat "$index")
    if [ "$(wc -c < "$index" | tr -d ' ')" != 65 ]; then stale=1; fi
    case "$digest" in ''|*[!0-9a-f]*) stale=1;; esac
    [ "${#digest}" = 64 ] || stale=1
    if [ "$stale" = 0 ]; then
        obj="$cache/blob-$digest.o"
        if [ -e "$obj" ] || [ -L "$obj" ]; then
            trusted_cache "$obj" file || { echo 'unsafe native object cache blob' >&2; exit 2; }
            [ "$(hash < "$obj")" = "$digest" ] || stale=1
        else
            stale=1
        fi
    fi
    if [ "$stale" = 1 ]; then rm -f "$index"; fi
fi
published=0
if [ ! -e "$index" ] && [ ! -L "$index" ]; then
    published=1
    set --
    if [ -n ]; then set -- "$@"; fi
    if [ "$gui" = 1 ]; then set -- "$@" -DTJ_NATIVE_GUI; fi
    if [ "$compiler_cache" = 1 ]; then set -- "$@" -DTJ_COMPILER_VALUE_CACHE_BUILD; fi
    if [ "$lto" = 1 ]; then set -- "$@" -DTJ_NATIVE_LTO_BUILD; fi
    if [ "$packed_profile" = 0 ]; then set -- "$@" -DTJ_DISABLE_PACKED_PROFILE; fi
    clang "$opt" ${ltoflag:+"$ltoflag"} -ffunction-sections -fdata-sections "$@" -c "$rt" -o "$work/runtime.o"
    digest=$(hash < "$work/runtime.o")
    obj="$cache/blob-$digest.o"
    [ ! -L "$obj" ] && [ ! -d "$obj" ] || exit 2
    chmod 600 "$work/runtime.o"
    mv -f "$work/runtime.o" "$obj"
    printf '%s\n' "$digest" > "$work/index"
    [ ! -L "$index" ] && [ ! -d "$index" ] || exit 2
    mv -f "$work/index" "$index"
fi
# Either branch above left a verified $digest and $obj. Refresh the blob's
# timestamp so eviction keeps recently used entries, then trim the cache.
touch "$obj" 2>/dev/null || true
tj_file_size() {
    case $(uname -s) in
        Darwin) stat -f '%z' "$1" 2>/dev/null || echo 0;;
        *) stat -c '%s' "$1" 2>/dev/null || echo 0;;
    esac
}

# tj_prune_cache DIR MAX_MB: keep the newest blobs under MAX_MB megabytes
# (0 disables eviction), then drop index files whose blob is gone.
tj_prune_cache() {
    prune_dir=$1
    case "$2" in ''|*[!0-9]*) return 0;; esac
    while [ "${2#0}" != "$2" ]; do set -- "$1" "${2#0}"; done
    [ -n "$2" ] && [ "${#2}" -le 13 ] && [ "$2" -le 1099511627776 ] || return 0
    prune_max=$(( $2 * 1048576 ))
    [ "$prune_max" -gt 0 ] || return 0
    prune_total=0
    for prune_file in "$prune_dir"/blob-*.o; do
        [ -f "$prune_file" ] || continue
        prune_total=$(( prune_total + $(tj_file_size "$prune_file") ))
    done
    if [ "$prune_total" -gt "$prune_max" ]; then
        # Oldest first. Blob names are fixed-width hex, so splitting is safe.
        for prune_file in $(cd "$prune_dir" && LC_ALL=C ls -1tr blob-*.o 2>/dev/null); do
            case "$prune_file" in blob-*.o) ;; *) continue;; esac
            hex=${prune_file#blob-}
            hex=${hex%.o}
            case "$hex" in *[!0-9a-f]*) continue;; esac
            [ "${#hex}" = 64 ] || continue
            prune_file="$prune_dir/$prune_file"
            trusted_cache "$prune_file" file || continue
            [ "$prune_total" -gt "$prune_max" ] || break
            [ -n "$(find "$prune_file" -type f -mmin +60 2>/dev/null)" ] || continue
            prune_size=$(tj_file_size "$prune_file")
            if rm -f "$prune_file"; then prune_total=$(( prune_total - prune_size )); fi
        done
    fi
    for prune_index in "$prune_dir"/*.index; do
        trusted_cache "$prune_index" file || continue
        prune_digest=$(cat "$prune_index" 2>/dev/null || true)
        case "$prune_digest" in ''|*[!0-9a-f]*) continue;; esac
        [ "${#prune_digest}" = 64 ] || continue
        [ -f "$prune_dir/blob-$prune_digest.o" ] || rm -f "$prune_index"
    done
    return 0
}

# tj_sweep_old_versions ROOT KEEP: remove owner-controlled selfhost-vN
# directories other than KEEP that have not changed for 30 days.
tj_sweep_old_versions() {
    sweep_root=$1
    sweep_keep=$2
    for sweep_dir in "$sweep_root"/selfhost-v[0-9]*; do
        [ -d "$sweep_dir" ] && [ ! -L "$sweep_dir" ] || continue
        sweep_name=$(basename "$sweep_dir")
        case "$sweep_name" in selfhost-v*[!0-9]*) continue;; esac
        [ "$sweep_name" != "$sweep_keep" ] || continue
        [ -n "$(find "$sweep_dir" -maxdepth 0 -type d -user "$(id -u)" -mtime +30 2>/dev/null)" ] || continue
        trusted_cache "$sweep_dir" directory || continue
        rm -rf "$sweep_dir"
    done
    return 0
}

if [ "$published" = 1 ]; then
    tj_sweep_old_versions "$cache_root" "$(basename "$cache")" || :
    tj_prune_cache "$cache" "${TJ_CACHE_MAX_MB:-2048}" || :
fi
# All native link clients publish complete executables, including direct
# bootstrap/test calls to this script. Parent directories must be trusted.
case "$output" in /*) ;; *) output="$PWD/$output";; esac
safe_output(){ [ ! -L "$output" ] && { [ ! -e "$output" ] || [ -f "$output" ]; }; }
safe_output || { echo 'unsafe native output destination' >&2; exit 2; }
output_work=$(mktemp -d "$(dirname "$output")/.tj-output.XXXXXX")
staged="$output_work/artifact"
clang -Wno-override-module "$opt" ${ltoflag:+"$ltoflag"} -ffunction-sections -fdata-sections -c "$ir" -o "$work/program.o"
set --
if [ "$gui" = 1 ]; then
    case $(uname -s) in
        Darwin) clang "$opt" -fobjc-arc -c "$root/runtime/gui/appkit.m" -o "$work/gui.o"
                set -- "$work/gui.o" -framework AppKit ;;
        Linux)
            backend=${TJ_GUI_BACKEND:-auto}
            if [ "$backend" = auto ]; then
                if [ -n "${WAYLAND_DISPLAY:-}" ]; then backend=wayland; else backend=x11; fi
            fi
            case "$backend" in
                wayland)
                    set -f
                    flags=$(wx-config --toolkit=gtk3 --cxxflags)
                    libs=$(wx-config --toolkit=gtk3 --libs core,base)
                    c++ -std=c++17 "$opt" $flags -c "$root/runtime/gui/desktop.cpp" -o "$work/gui.o"
                    set -- "$work/gui.o" $libs -lstdc++ ;;
                x11)
                    clang "$opt" -c "$root/runtime/gui/x11.c" -o "$work/gui.o"
                    set -- "$work/gui.o" -lX11 ;;
                *) echo 'TJ_GUI_BACKEND must be auto, wayland or x11' >&2; exit 2 ;;
            esac ;;
        *) echo 'TJ native GUI backend unavailable on this platform' >&2; exit 1;;
    esac
fi
if [ "$(uname -s)" = Linux ]; then
    clang "$opt" ${ltoflag:+"$ltoflag"} ${ldflag:+"$ldflag"} "$stripflag" "$work/program.o" "$obj" "$@" -pthread -ldl -lm -o "$staged"
else
    clang "$opt" ${ltoflag:+"$ltoflag"} ${ldflag:+"$ldflag"} "$stripflag" "$work/program.o" "$obj" "$@" -pthread -o "$staged"
fi

safe_output && [ -f "$staged" ] && [ ! -L "$staged" ] || exit 2
chmod 755 "$staged"
case $(uname -s) in
    Linux) mv -fT "$staged" "$output";;
    Darwin) mv -fh "$staged" "$output";;
esac
