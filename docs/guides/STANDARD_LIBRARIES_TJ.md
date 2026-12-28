# Native standard libraries

Each algorithm is implemented in TJ. Use a native compiler build of R52
or later. Python supplies independent reference codecs for qualification.

| Module | Public entry points |
| --- | --- |
| `lib/regex` | `compile`, `search`, `matchPrefix`, `fullmatch`, `findAll`, `split`, `replaceAll` |
| `lib/archive` | `file` and `directory` create in-memory entries |
| `lib/zipfile` and `lib/tarfile` | `encode(entries)`, `decode(bytes, limit)`, `read(path)`, `write(path, entries)` |
| `lib/gzip`, `lib/bzip`, and `lib/xz` | `compress(bytes)`, `decompress(bytes)`, `decode(bytes, limit)` |
| `lib/deflate` | `compress(bytes)`, `decompress(bytes, limit)` for raw DEFLATE |
| `lib/crypto` | `md5`, `sha256`, `aesEncryptBlock`, `aesDecryptBlock`, `aesGcmSeal`, `aesGcmOpen` |

## Regex

```tj
import "lib/regex"

fn main():
    let pattern = regex::compile("^([A-Za-z]+)-(\\d{2,4})$")
    let result = regex::fullmatch(pattern, "item-2026")
    if result.found:
        println(result.groups[1], result.groups[2])
```

A match has zero-based Unicode scalar offsets `start` and `end`.
`groups[0]` is the whole match. An unmatched capture has an empty
string. The engine supports alternatives, capture and noncapture groups,
ranges, negated classes, ASCII shorthand categories, anchors and greedy
or lazy repetition. The dot excludes newline. Patterns can use up to 16
captures, 512 pattern scalars, and 4,096 instructions. Matching has a
shared step budget. Named groups, inline flags, and pattern
backreferences are outside this release's regex syntax.

Since R53, lookaround tests at the current position without advancing it.
The assertion itself contributes zero characters to the match.

| Assertion | Syntax | Example |
| --- | --- | --- |
| Positive lookahead | `(?=...)` | `\d+(?= USD)` matches `50` in `50 USD` |
| Negative lookahead | `(?!...)` | `cat(?!s)` matches `cat` in `a cat` |
| Positive lookbehind | `(?<=...)` | `(?<=\$)\d+` matches `50` in `$50` |
| Negative lookbehind | `(?<!...)` | `(?<!-)\b\d+` skips `42` in `-42` |

Lookbehind requires a fixed number of Unicode scalars. For example,
`(?<=é|水)` has width one and `(?<=\d{2})` has width two.
`(?<=a+)` raises a compile error. Groups in successful positive
assertions can contribute captures. Nested assertions share the pattern's
instruction limit and the match's step budget.

For replacement strings, `\\0` references the whole match, `\\1` through
`\\9` reference captures, and `\\\\` inserts a backslash. The TJ source
string applies its own escaping first.

## Archives and codecs

```tj
import "lib/archive"
import "lib/tarfile"
import "lib/gzip"

fn main():
    let file = archive::file("readme.txt", "Hello from TJ".encode())
    let entries = []archive::Entry{file}
    let packed = gzip::compress(tarfile::encode(entries))
    let unpacked = tarfile::decode(gzip::decompress(packed), 1048576)
    println(unpacked[0].data.decode())
```

ZIP uses classic single-volume stored and DEFLATE entries with UTF-8 or
CP437 names. The reader supports data descriptors. ZIP64, archive encryption
and other ZIP compression methods are outside this release. TAR handles
regular files and directories, USTAR prefix fields, and PAX path and size
records. Archive APIs return entries in memory. Archive paths must be
relative and free of parent traversal. Directories in an entry list
carry empty data.

`zipfile::decode` and `tarfile::decode` check the whole entry list through
`archive::check` before returning it. They reject duplicate paths, a regular
file that is also used as a directory, and paths that collide when letter case
is ignored, as they would on macOS and Windows volumes. An explicit directory
may appear after its children. Implicit parent directories with differing case are also rejected. Names are not Unicode-normalized, so two names
that differ only in normalization form are accepted; extraction code must
still create files exclusively and never overwrite an existing file.

Gzip supports concatenated members, stored blocks and both DEFLATE tree
types on input. Bzip2 uses standard block sorting and Huffman coding with
CRC validation. The reader rejects legacy randomized blocks. XZ supports
the LZMA2 filter and the none, CRC-32, CRC-64 and SHA-256 check modes. XZ
filter chains such as BCJ and Delta are outside this release. The encoders
favor bounded memory and straightforward implementation.

The default decompression limit is 16 MiB per call. A caller can use
`decode(data, limit)` to set a lower limit or allow up to 64 MiB. Compression
takes at most 16 MiB per call. ZIP and TAR do not create archive members
on disk when reading.

## Digests and encryption

```tj
import "lib/crypto"

fn main():
    println(crypto::sha256("abc".encode()).hex())
```

MD5 and SHA-256 return raw digest bytes. MD5 is available for legacy
compatibility. AES accepts 16-, 24-, or 32-byte keys. The block functions
take exactly 16 bytes. Use AES-GCM for authenticated messages. Supply
a distinct 12-byte nonce for every seal operation with a key.
`aesGcmSeal(key, nonce, plaintext, aad)` returns ciphertext followed by
the 16-byte tag. `aesGcmOpen(key, nonce, sealed, aad)` checks the tag before
decrypting and throws on authentication failure. Pass empty bytes if
there is no associated data.

R53 calculates AES substitutions and GCM authentication with fixed-work
arithmetic and removes secret-indexed lookup tables from AES and AES-GCM.
The authentication check accumulates differences across all 16 tag bytes
before deciding whether to decrypt. The portable implementation has
functional vector coverage. An independent timing and side-channel
review of the compiled implementation remains pending.

Do not use the AES functions to protect secrets from an attacker who can
measure how long operations take, including remote clients of a service, until
that review is complete. Source-level fixed-work arithmetic does not guarantee
constant-time machine code: the compiler may introduce branches, and
allocation and garbage collection add timing variation. For such uses, call
TLS through the platform library or an audited external library. Hashing
public data and other uses that no attacker can time are not affected.

## Format references

- [DEFLATE, RFC 1951](https://www.rfc-editor.org/rfc/rfc1951) and [gzip, RFC 1952](https://www.rfc-editor.org/rfc/rfc1952)
- [ZIP APPNOTE](https://pkware.cachefly.net/webdocs/casestudies/APPNOTE.TXT), [bzip2 manual](https://sourceware.org/bzip2/manual/manual.html), and [XZ format](https://tukaani.org/xz/format.html)
- [MD5, RFC 1321](https://www.rfc-editor.org/rfc/rfc1321) and [MD5 usage guidance, RFC 6151](https://www.rfc-editor.org/rfc/rfc6151)
- [SHA-256, FIPS 180-4](https://csrc.nist.gov/pubs/fips/180-4/upd1/final), [AES, FIPS 197](https://csrc.nist.gov/pubs/fips/197/final), and [GCM, SP 800-38D](https://csrc.nist.gov/pubs/sp/800/38/d/final)
