# Native object cache and link script

## Where things live

* Go driver cache: `<cache root>/v5/` (blob files named `blob-<sha256>.o` plus
  `*.index` input-key files).
* Shared linker (`dist/scripts/link-native.sh`) cache: `<cache root>/selfhost-v2/`
  with the same layout.
* `<cache root>` is `TJ_CACHE_DIR`, else the platform cache directory
  (`$XDG_CACHE_HOME` or `~/.cache` on Linux, `~/Library/Caches` on macOS) plus
  `tj/objects`. It must be absolute, owned by you and closed to group and others.

## Trust and verification

Every cache path must be a regular, non-symlink entry owned by the current user
and not writable by group or others; blobs must have a single hard link. Unsafe
entries abort the build. Corrupt, missing or truncated entries are a cache
*miss*: the index is dropped and the object is rebuilt.

## Housekeeping

* `TJ_CACHE_MAX_MB` (default 2048, `0` disables eviction) caps the total blob
  size. After a miss publishes a new entry the least recently used blobs are
  removed first. Blobs younger than one hour are never removed, so concurrent
  builds cannot lose a blob they are about to link. Index files whose blob is
  gone are deleted. A cache hit refreshes the blob's modification time.
* Directories of older cache versions (`vN`, `selfhost-vN`) that have not
  changed for 30 days are removed.

## The link script

`tjc` runs `dist/scripts/link-native.sh` for GUI and shared-linker builds. It is
looked up beside the compiler (`<dir>`, then `<dir>/../lib/tj`), and only then
under an absolute `TJ_BUILD_SCRIPTS_ROOT` (a fallback for source checkouts; it
never overrides an installation). The file and each directory up to the root
must be owned by you or root and not writable by group or others. The current
directory is never searched.

TJ builds only on Linux and macOS.
