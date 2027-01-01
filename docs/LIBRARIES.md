# TJ library reference — R56.1 development preview

The modules in `lib/` are native TJ libraries unless a documented platform bridge is required. Import a module by source path (for example `import "lib/math"`), call namespaced declarations with `::`, and use their actual signatures in source as the final reference. Older flat imports (notably BitTorrent) expose unqualified names. These are implemented subsets, not promises of upstream library compatibility. The frozen VM does not implement all native services. Build and qualification commands assume the source root.

## Core API conventions

Use exceptions for failed operations. New checked APIs can call
`raiseError(code, message)` and callers can catch `Error`, inspect its stable
`errorCode(error)`, or use `errorMessage(error)` for display. Some existing
APIs still throw text or domain values. This includes rich failures such as
the download report carried by `DownloadFailure`. Reserve `Option[T]` for
ordinary absence and booleans for predicates or nonblocking `try` operations.
Existing explicitly result-valued entry points remain available for code
that needs to pass outcomes as data. For example, use `torrentLoad` and
`btDownload` for the throwing BitTorrent APIs.

`parseInt(text)` is the checked signed decimal parser. It accepts an optional
ASCII sign and requires all remaining characters to be decimal digits.
Invalid text and overflow throw `Error` with codes `InvalidInteger` and
`IntegerRange` respectively. `toInt(text)` is a deprecated alias. `mapInt`
also reports `MissingKey`, and `asInt` reports `TypeMismatch` for a value
whose runtime type is different. `writeBytes`, `zipfile::write`, and
`tarfile::write` return no value and throw if the write fails.

`args() -> []string` returns a fresh array of application arguments in order.
It excludes the executable name (`argv[0]`) and preserves empty strings,
including arguments at the beginning or end of the list. An invocation
with zero application arguments returns an empty array. Check the array
length before indexing when an argument is optional.
`arg(i)` is the compatibility lookup and returns `""` for a negative or
out-of-range index as well as for a present empty argument.

Collections use free functions such as `len(items)`, `push(items, value)`,
`mapGet(map, key, fallback)`, `mapHas(map, key)`, and `mapDelete(map, key)`
(boolean success). `pop(items)` and `removeAt(items, index)` remove and return
an element, throwing for an invalid index or empty pop. Array methods
`items.pop()` and `items.removeAt(index)` select the builtin even when a
user function shadows the free name. Map deletion preserves order, clears
removed references, compacts periodically and shrinks sparse backing
storage. Its expected amortized cost is O(1), not a worst-case guarantee.
Import `lib/sort` for `sort::ascending[int](items)` (or another ordered type,
such as `string` or `float64` without NaNs) and
`sort::ascendingBy[Record](items, fnref[Record,Record,bool](less))`.
The default is stable bottom-up buffered merge sort: O(n log n) worst-case
time, O(n) auxiliary element slots in one scratch array reused for every
merge, and constant algorithm call depth. Already ordered runs skip
merging. For memory-bound workloads, use `sort::ascendingInPlace[T](items)`
or `sort::ascendingByInPlace[T](items, comparator)`: stable rotation merge
sort, no auxiliary array, O(log n) call stack, O(n log² n) worst-case
time. Both variants mutate the original sequence without cloning the
referenced elements. The comparator must define a consistent strict weak
order and must not mutate the array being sorted. Equal keys retain their
original order. Text supports
`text.slice(start, count)`, with the same Unicode scalar positions and
clamping as `substr(text, start, count)`.

## Native imports and FFI

Every public service module requires a direct source-local native import:
`native/archive`, `native/bittorrent`, `native/compression`,
`native/concurrency`, `native/crypto`, `native/filesystem`,
`native/ffi`, `native/gui`, `native/math`, `native/network`,
`native/process`, `native/sqlite`, and `native/tls`. Imports grant access
to unqualified registry-owned names, cannot be aliased and are not
transitive. Core primitives (including CLI arguments, environment,
clocks, printing, collections and byte methods) remain implicit.
Compiler-only operations retain their independent internal access gate.

`ffiCall(library, symbol, signature, args)` calls the actual platform C
ABI using libffi. Use an absolute path to a trusted shared library and
the exact exported C prototype. The signature is a `[]string` with
result first; arguments are `[]any`. The result is `any`.
Supported descriptors:

| Descriptor | TJ representation |
|---|---|
| `i8/u8/i16/u16/i32/u32/i64/u64` | boxed integer, narrow ranges checked; u64 uses the 64-bit integer bit pattern |
| `f32/f64` | float64, converted to the specified ABI width |
| `void` | return only, no result |
| `cstring` | copied NUL-terminated UTF-8, maximum 1 MiB; embedded NUL rejected; returned strings are copied |
| `ptr` | opaque native address token, including null |
| `struct(i32,f64,...)` | natural C layout, fields in order as `[]any` (recursively for nested structs); `ffiField(value,index)` reads a returned field |
| `callback(i32,i32,i32)` | first descriptor is callback return, then arguments; pass a handler from `ffiHandler(fn)` |

Natural-layout structs are passed and returned by value. Up to 64
arguments, 512 type nodes and eight levels of nesting are supported.
For variadic calls, insert a separate `"..."` entry after at least one
fixed argument; apply C default promotions (`f64`, `i32`/appropriate
promoted integer rather than `f32` or narrow integers). Do not describe
unions, packed structs, bitfields or target-specific calling conventions
as natural structs.

`ffiSymbol(library, symbol)` resolves an opaque address; call a function
address with `ffiCallPtr(pointer, signature, args)`. Libraries (up to 128
paths) stay loaded for the process lifetime to preserve foreign addresses.
`ffiIsNull(pointer)` checks null. `ffiAlloc(size)` creates an unmanaged
owned buffer (up to 64 MiB); `ffiRead(pointer,offset,count)` and
`ffiWrite(pointer,offset,bytes)` accept only live owned buffers and check
bounds. Call `ffiFree(pointer)` exactly once, preferably in `finally`.
A call pins owned buffers until it returns; do not free, read or write them
concurrently during that call. Borrowed foreign addresses have no TJ
dereference API and their lifetime is the caller's responsibility.
A foreign address alias is not an ownership token.

`ffiHandler(namedFunction)` requires a named `fn(values:[]any)->any`
with the indicated native ABI. The callback receives copied arguments;
its result is marshaled using the descriptor. Callback trampolines are
valid only during the enclosing call, must run synchronously on its
calling thread and cannot be retained. Callback-bearing calls from a
running fiber are rejected. Handler exceptions propagate after the C
call returns; foreign-thread callbacks fail. C-string and owned-buffer
callback returns are rejected. Persistent, asynchronous callbacks and
arbitrary C aggregate layouts remain unsupported.

Foreign code is trusted native code, not sandboxed. Exact prototypes
and pointer lifetimes are the caller's responsibility; an incorrect ABI
or an invalid foreign pointer may crash or corrupt the process.
Development headers are required to build the runtime; libffi is
resolved at runtime only when used. A missing library or unsupported ABI
throws rather than guessing a calling convention.

```tj
import "native/ffi"

fn main():
    # A trusted library exporting int64_t add(int64_t, int64_t).
    println(asInt(ffiCall(arg(0), "add", ["i64","i64","i64"], []any{2,3})))
```

For binary builders, `buffer.extendRange(source, offset, count)` appends
a checked span of bytes or bytearray directly, including self-append.
It avoids an intermediate bytes object and does not modify the output
on invalid bounds.
Optimized native builds also fuse the idiomatic
`buffer.extend(bytesSlice(source, offset, count))` for an immutable
bytes source, preserving the original `bytes slice out of range` error.
No source migration is needed for this pattern. The explicit span API
remains useful for mutable sources and unoptimized builds.

## Tasks and typed mailboxes

`spawn(worker, argument)` returns an opaque `Task`. The worker takes one
argument and returns an `int`, which `join(task)` returns after the worker
completes. `taskCancel(task)` requests cooperative cancellation.
Use `Option[Task]` for an idle slot. Joining consumes the handle for
subsequent joins, including when the joined worker raises an exception.

Import `lib/concurrency` for `concurrency::Mailbox[T]`. Create a mailbox
with `concurrency::mailbox[T](capacity)` where capacity is 1 through 65,536.
`trySend[T](mailbox, value)` returns false when the queue is full and
`send[T](mailbox, value)` throws `MailboxFull` in that case. `tryReceive[T](mailbox)`
returns `Option[T]` and removes the oldest value when present.
`destroyMailbox[T](mailbox)` releases the mutex after all producers and
consumers stop. Payloads are shared references. Synchronize conflicting
mutations or transfer ownership on send. This mailbox is separate from the
GUI toolkit's string message queue.

## Core, math and randomness

`lib/functional` supplies typed `optionMap`, `resultMap`, `resultMapErr`, `resultAndThen`, `optionAndThen`, and explicit mutable capture cells. Ordinary captures are shallow snapshots; see the [language rules](LANGUAGE_SPEC.md). `lib/binary` contains checked span, byte-order, bit stream and CRC helpers; `big(data, offset, width)` and `little` support widths 0–7 and reject truncated spans, and `zeros(count)` creates a typed integer array.

`lib/math` uses binary64 and checked signed-64-bit integer results; the platform libm bridge supplies native scalar operations. Constants are zero-argument functions.

| Group | Functions |
|---|---|
| Constants | pi, e, tau, inf, nan |
| Rounding/bounds | abs, fabs, min, max, clamp, ceil, floor, trunc, round, fmod, remainder, fma, modf |
| Roots/powers/logs | sqrt, cbrt, pow, exp, exp2, expm1, log, log2, log10, log1p |
| Angles/trig | sin, cos, tan, asin, acos, atan, atan2, sinh, cosh, tanh, asinh, acosh, atanh, hypot, degrees, radians |
| Integers | factorial, gcd, lcm, comb, perm, isqrt |
| Float properties | isfinite, isnan, isinf, signbit, isclose, copysign, frexp, ldexp, nextafter, ulp |
| Arrays | fsum, prod, mean, dot, sumprod, dist |
| Special | gamma, lgamma, erf, erfc |

```tj
import "lib/math"

fn main():
    println(math::sqrt(144.0), math::comb(10, 3))
    let a = []float64{
        1.0,
        2.0,
    }
    println(math::dot(a, []float64{3.0, 4.0}))
    let fraction, whole = math::modf(-3.5)
    println(fraction, whole)
```

`abs` takes an int, `fabs` a float. `round` uses nearest, ties-to-even; ceil/floor/trunc/round return int. `frexp` returns (float64,int), `modf` returns fraction then integer part, and `ldexp` takes an integer exponent. `isclose` requires relative and absolute tolerances explicitly. Errors are `math::MathError.Domain(message:string)` and `math::MathError.Overflow(message:string)`. Checked integer functions reject overflow (e.g. abs(INT64_MIN), factorial(21)); comb/perm return 0 for k > n and reject negatives. Float min/max use fmin/fmax semantics. Finite overflow is checked; underflow is permitted. `fsum` uses bounded partials, `dot` sums rounded products, `sumprod` and `mean` use bounded exact finite accumulation with one binary64 rounding, and `dist` uses iterative hypot. Do not mutate the input arrays concurrently.

`random()`, `randomBelow(upper)` and inclusive `randint(low,high)` obtain OS entropy (bounded to at most 2^53 outcomes; invalid intervals throw). `seededRandom(seed)`, `nextRandomInt`, `nextRandom`, `nextRandomBelow` implement independent Park–Miller 48271 generators, with integer state 1..2147483646 and reproducible sequences. Synchronize shared generators. Seeded generators are not cryptographically secure.

`lib/child` exposes `start(executable,args)`, `read`, `status`, `terminate`, `kill`, and `close`. Use a trusted absolute executable path; there is no shell or PATH search. The main task owns the handle, read is nonblocking (8192 bytes maximum), status is -1 while running, and close releases an exited child, discarding unread output. Manage the child handle explicitly; see [runtime resource boundaries](RUNTIME.md).

## JSON and YAML

Ordinary unescaped JSON strings (including MVT fields) decode directly from
validated source spans in optimized builds. Escaped strings use bulk ordinary
runs and the existing Unicode escape handling.


`lib/json` validates bounded JSON bytes and keeps numeric text; `parse`, `valid`, `kind`, `stringValue`, `numberText`, `boolValue`, `items`, `members`, `orderedMembers`, `array`, object-building and quoting functions operate on the native document model. Construct documents with `fromString`, `fromInt`, `fromFloat`, `fromBool`, `nullValue` and `object`. Incremental input uses `incremental/feed/finish`; NDJSON uses `lineReader/feedLines/finishLines/encodeLine`. Limits: 1 MiB per document, depth 64, 4096 members/items and at most 4096 records per feed. Use its typed accessors rather than parsing text with regular expressions. `python3 scripts/build/derive-json.py` derives the supported typed JSON adapters.

`lib/yaml` has two layers:

| Purpose | API |
|---|---|
| Graph representation | compose, compose_all, resolved_tag, dump_graph, dump_graph_all |
| Safe construction | construct_safe, safe_load, safe_load_all, safe_dump, safe_dump_all, dump_options, safe_dump_with, safe_dump_all_with |
| Explicit lossy projection | project_json, project_json_all |
| Mapping/sequence access | get, get_or, has, fields, at, items |
| Inspect | kind, string_value, int_value, number_text, bool_value |
| Construct | from_string, from_int, from_float, from_bool, null_value, field, mapping, sequence, documents |

```tj
import "lib/yaml"

fn main():
    let config = yaml::safe_load("server:\n  host: localhost\n  ports: [8080, 8443]\n".encode())
    let server = yaml::get(config, "server")
    println(yaml::string_value(yaml::get(server, "host")))
    println(yaml::int_value(yaml::at(yaml::get(server, "ports"), 0)))
```

Mappings distinguish absent keys from present null. `get` throws if absent; `get_or` uses the fallback only for absence. Sequence indices are zero-based. Graph root is an index into nodes (empty graph root -1); mapping children alternate key/value indices and aliases are identity-preserving edges, including cycles. Tags are data, never code. Graph emission preserves meaning/identity, not comments or exact layout. Safe JSON construction rejects cycles, complex keys, nonfinite values, unsupported tags and duplicate projected keys; the explicit lossy projection is different. YAML 1.2 core scope includes block/flow, quoted/plain/folded/literal scalars, explicit keys, tags, anchors and aliases. Bounds: 1 MiB aggregate input/output, 256 documents, 48 recursion levels, 32,768 nodes, 4,096 entries per collection, 128 anchors and 4,096 aliases/expansions. No unconstrained streaming or arbitrary object constructors. Pinned upstream event-suite and PyYAML tests are reference oracles only.

## Regex

`lib/regex`: `compile`, `search`, `matchPrefix`, `fullmatch`, `findAll`, `split`, `replaceAll`.

```tj
import "lib/regex"

fn main():
    let p = regex::compile("^([A-Za-z]+)-(\\d{2,4})$")
    let result = regex::fullmatch(p, "item-2026")
    if result.found:
        println(result.groups[1], result.groups[2])
```

Offsets are zero-based Unicode scalars, group 0 is the whole match, an unmatched group is empty. Supports alternatives, capture/noncapture groups, ranges, negated classes, ASCII shorthand categories, anchors, greedy/lazy repetition, positive and negative lookahead, fixed-width lookbehind; dot excludes newline. Bounds: 16 captures, 512 pattern scalars, 4,096 instructions, shared step budget. Named groups, inline flags and backreferences are outside scope.

## Archives, codecs and crypto

| Module/namespace | Entry points |
|---|---|
| archive | file, directory, check; typed Entry, Member, Metadata |
| zipfile | encode, decode(bytes, limit), read(path), write(path, entries); stream, addFile, finish, readDirectory |
| tarfile | encode, decode, read, write, memberHeader, readDirectory |
| gzip, bzip, xz | compress, decompress, decode(bytes, limit), decodeFile |
| deflate | compress, decompress(bytes, limit) |
| archiveio | reader, writer, read, write, copy, startOutput and checked descriptor-based I/O |
| archivemanager | defaults, quiet, create, open, extract, close |
| crypto | md5, sha256, startSHA256, updateSHA256, finishSHA256, aesEncryptBlock, aesDecryptBlock, aesGcmSeal, aesGcmOpen |

```tj
import "lib/archive"
import "lib/zipfile"

fn main():
    let entries = []archive::Entry{archive::file("hello.txt", "Hello".encode())}
    let encoded = zipfile::encode(entries)
    println(zipfile::decode(encoded, 1024)[0].data.decode())
```

In-memory helpers default to 16 MiB decompression and allow a checked explicit limit up to 64 MiB; compression takes at most 16 MiB (see each codec for its specific checks). ZIP supports stored and DEFLATE and ZIP64 for the file-oriented writer/index; TAR supports regular files/directories and supported path extensions (plain or gzip/bzip2/XZ). Gzip handles concatenated members and stored/fixed/dynamic blocks; bzip2 validates CRC and rejects randomized legacy blocks. XZ handles LZMA2 and none/CRC32/CRC64/SHA256 checks, not arbitrary BCJ/Delta chains. The streaming reader allows dictionaries up to 48 MiB.

The R55/R55.2 archive manager and file APIs use bounded chunk I/O with a 1 TiB stream ceiling, not the memory helper budget. Compressed TAR browsing decodes to temporary disk, indexes keep member metadata in memory, and sources are planned with verified file identities. Creation refuses clobbering, checks cancellation and source changes before publication. Extractors validate names before writing into a private destination and clean up interrupted work. Reject absolute/parent traversal, duplicates, file-vs-directory collisions, case-fold/canonical-equivalence collisions in portable file plans, reserved device names and unsafe path characters. The in-memory helper does not normalize Unicode names. Never trust names from unvalidated archives; no symlinks, special files, encryption or multi-volume ZIP support is claimed. Handles/temporary scratch must be closed/released; supply adequate disk space.

Reproducible archive creation defaults on: stable byte-order names, normalized timestamps/permissions and zero TAR owner/group; metadata-preserving mode retains supported source metadata. Archive filtering searches the whole index; marked entries persist across pages/filters and the selected row is retained during browsing. GUI limits: 64 chosen roots, 256 directory levels, independent hidden/metadata/VCS filters; no fixed expanded-member cap. ZIP compression levels select store/DEFLATE; bzip2 levels choose block sizes. Build `examples/tj-archive-gui.tj` for archive browsing, extraction and cancellation. See [testing](TESTING.md) for interoperability and large-file qualification.

MD5/SHA256 return raw digest bytes; MD5 is legacy only. Phase 2 uses native `uint32` digest words and rotations, eliminating the bitwise emulation tables. SHA-256 streaming state is created with `startSHA256()`, updated via `updateSHA256(state, data)`, and finalized once using `finishSHA256(state)`; its obsolete XOR and power-table fields have been removed. AES byte arithmetic uses native bitwise operations; GHASH uses two scalar `uint64` limbs without per-block product/factor arrays. Existing byte input/output and authentication semantics are unchanged. AES accepts 16/24/32-byte keys, block functions exactly 16 bytes, GCM 12-byte distinct nonce per key, ciphertext followed by 16-byte tag; authentication failure throws before plaintext is returned. R53 removes secret-indexed tables and uses fixed-work authentication comparison. No independent machine-code timing/side-channel audit is claimed; use audited TLS/external crypto for security-sensitive workloads with observable timing. Source fixed-work arithmetic does not guarantee constant-time execution or GC behavior.

## SQLite and Redis

The serialized SQLite C compatibility bridge keeps a single bounded exact-SQL
lexical cache per connection (at most 65,536 source bytes and 4,096 tokens).
Repeated statements get a fresh cursor over the cached tokens.
`sqlite::queryParsedSessionResult` and `sqlite::queryParsedPagerResult`
accept a cursor returned by `sqlite::parseStatement` for the exact SQL
provided, like `executeParsed`. They rebind parameters, resolve current
schema and query against current tables or pager state; no schema-dependent
plans or result rows are cached. Existing prepared statements and
`sqlite3_reset` semantics are unchanged.


The TJ SQLite and Redis engines run without linking upstream database engines. Upstream SQLite/Python are interoperability oracles. PostgreSQL is outside this project. They are previews, not drop-in production replacements.

`lib/sqlite`: typed Value, Row, session/workspace operations (`newSession`, `execute`, `querySession`, `integerValue`, `textValue`); `lib/sqlite_rollback` (namespace rollback) and `lib/sqlite_wal` (wal) provide file pagers and transactions. C callers can build the static sqlite3 adapter, not a full upstream ABI.

```tj
import "lib/sqlite"

fn main():
    let db = sqlite::newSession()
    let none = []sqlite::Value{}
    sqlite::execute(db, "CREATE TABLE players (id INTEGER PRIMARY KEY, name TEXT)", none)
    sqlite::execute(db, "INSERT INTO players VALUES (?, ?)", [sqlite::integerValue(1), sqlite::textValue("Ada")])
    let rows = sqlite::querySession(db, "SELECT name FROM players WHERE id = ?", [sqlite::integerValue(1)])
    println(rows[0].values[0].data.decode())
```

| Area | Current R49-era supported subset and limits |
|---|---|
| Pager | DELETE-mode and shared WAL at eight page sizes (512–65536); hot journal recovery, locking/savepoints, checkpoint/truncate, UTF-8/UTF-16LE/BE, multi-page rowid and supported WITHOUT ROWID tables/indexes. Structural edits may rebuild bounded images; general incremental balancing remains open. |
| Shared WAL | createShared / createSharedSized / initializeShared; beginShared, commitShared, checkpointShared, truncateShared. Detached snapshots and busy/stale snapshot errors require caller retry/rollback. Read-only WAL needs an existing shared index and usable read mark. Eligible 4 KiB UTF-8 ascending BINARY secondary-key same-leaf updates are incremental. |
| SQL | Supported DDL/DML, constraints, indexes, foreign keys, views, CTEs, triggers, chained joins including NATURAL/USING, grouping/FILTER, compound queries, expressions/casts, numeric RANGE windows, named window chaining and supported PRAGMAs. Full grammar/planner, collations and DML semantics remain incomplete. |
| JSON | json_each/json_tree (optional path), JSON5 common syntax, JSONB and scalar json/jsonb/json_extract/jsonb_extract/json_valid/json_type/json_array_length subsets. |
| FTS5 | Ordinary content-backed tables, default Unicode61 remove_diacritics 0/1/2, ASCII and trigram tokenizers, terms/prefix/phrase/Boolean/NEAR/column scopes, BM25 scores, supported inserts/updates/deletes and segment rebuilds. External/contentless writes, Porter/custom tokenizers, full grammar and extension ABI remain open. |
| R-Tree | Read/write rtree and rtree_i32, auxiliary columns, finite supported 32-bit coordinates; eligible same-shape writes update affected leaves, structural writes rebuild. |
| Transactions | Supported attached DELETE-file participants use super-journal recovery. Full mixed-WAL/memory multi-database coverage not claimed. |
| Backup | Bounded physical image (256 MiB) preserves opaque schema, overflow and free pages. External commits on file-backed DELETE/WAL sources restart active backup; destination locks between steps. Not upstream page-at-a-time or complete snapshot behavior. |
| Static C API | Prepared SELECT metadata, positional/named bindings, read-only/WAL modes, busy/snapshot handling, UTF-8/UTF-16 subset, scalar/aggregate/window callbacks, hooks, serialize/deserialize (64 MiB), open/backup and value/statement helpers. Custom VFS registration and DELETE provider callbacks, not custom WAL/shared memory or full VFS/extension ABI. |

The database owner must coordinate use of a connection/handle shared between threads. Read/write descriptors are generation-checked; use proper sync, close and journal protocols. C VFS providers own their durability responsibilities and callback lifetime. Snapshot/export replacement is intended for caller-owned private paths; do not overwrite arbitrary active databases. See [runtime](RUNTIME.md#native-file-binary-and-process-boundaries).

```sh
sh scripts/build-sqlite3.sh ./tjc-stage2-rebuilt ./build/sqlite3
clang app.c -Ibuild/sqlite3 build/sqlite3/libtjsqlite3.a -pthread -o app
```

On Linux add `-ldl -lm`. See [tests/db](../tests/db) for R44–R49 interoperability workloads, pager and WAL qualification.

`lib/redis` provides `new`, `parse`, `execute`, `client`, `dispatch`, `saveAof`, `loadAof`. The loopback RESP2 demo serializes bounded operations for strings, hashes, lists, sets, expiry, basic transactions and connection commands; database zero only. AOF rewrite/replay has bounded supported commands including expiry persistence, not full Redis RDB/RESP3, pub/sub, replication, clustering or scripting. No authentication; keep the demo local. Test limits include 64 connections, 8 MiB per bulk argument and 1,024 arguments. Use the current compatibility fixtures, not a claim of complete Redis parity.

## TCP, TLS, HTTP and web

`lib/tcp` owns numeric IPv4/IPv6 connects, DNS resolution/host connects, local listeners, deadline-based accept/read/write. APIs: connect, connectHost, resolve, listenLocal, accept, acceptMaybe, sendAll, readInto, receiveExact, close, closeListener. Timeout is typed `tcp::Timeout.Expired(operation)`; single-owner mutable stream records must not be used after close or shared concurrently. Read cap 1 MiB per operation. The listener belongs to the caller.

`lib/tls` wraps TCP with verified OpenSSL 3 streams: available, connect, wrapServer, clientContext, serverContext, connectContext, wrapContext, resumed, closeContext. Numeric endpoints are separate from the verification name; validate certificate chain and host/IP, use the provider default CA or explicit CA path. TLS ≥1.2, no plaintext or insecure-verification fallback. Optional trusted absolute library override `TJ_TLS_LIBRARY`; streams use a bounded 256-handle native table, with a separate cap of 64 reusable TLS contexts; TLS 1.2 resumption tested, TLS 1.3 timing provider-dependent. Explicit close attempts close-notify once; no ALPN, interactive PEM passwords or arbitrary IDN/scoped-IPv6 DNS support. Some platform providers are optional for non-TLS programs.

`lib/http`: parse, parseHead, reader, readNext, readRequest, header, trailer, response, text, setHeader, encode, encodeConnection, get. HTTP/1.0 and 1.1 origin-form; Host required for 1.1, headers 16 KiB and 64 fields, body 1 MiB, response 32 fields/16 KiB; chunk count 4096. Reject ambiguity between Content-Length and Transfer-Encoding, duplicate/folded headers, malformed chunks, controls and unsupported coding. Declared trailers only, restricted integrity-field allowlist, no overriding headers. Reader maintains pipeline bytes under one deadline. Loopback Host validation is performed by listeners before dispatch/upgrades including keep-alive; in-process dispatch is not a listener. These checks do not establish full browser security or production deployment suitability.

`lib/web`: router/add, addStream, useGuard, useAuthorizer, useFilter, query/decode, dispatch, jsonResponse, serve, serveTLS, serveTLSContext, serveUntil. Routes support typed handlers, path parameters and middleware. Freeze routes during serving; the caller owns the listener. Each connection task owns its stream, and a full concurrency pool stops accepting (kernel backlog backpressure). Limits are 1–128 workers, 1–100 requests per connection, 1–120000 ms deadline. `serveUntil` uses an atomic shutdown flag; join workers before releasing shared resources. Build the local demo:

```sh
./tjc-stage2-rebuilt build examples/tj-web-demo.tj -O3 -o tj-web-demo
./tj-web-demo 8080
```

The demo binds IPv4 loopback only. Args: port, optional connection count (0 unlimited), requests per connection, concurrency (1–128, default 16), request timeout ms (1–120000, default 5000), optional cert/key and client CA. Positive connection count defaults to one request per connection; otherwise 100. No public-production server claim.

`lib/web_features` provides HTML escaping, form/query/cookie helpers, security headers and optional explicit CORS. Static files register fixed trusted paths with a 1 MiB limit (`addStatic/addStaticFile`). `addStaticFile` calls `readBytes` before checking the limit, so it does not bound the initial file allocation: register only trusted regular files whose size was checked by the application before loading. Form bodies are limited to 16 KiB, multipart to 1 MiB. Use trusted destinations for `saveUpload`, never raw client filenames. `compressPublic` is for public responses, not secret-bearing content.

Sessions: `sessions/createSession/findSession/revoke/closeSessions`, `sessionFromRequest/setSessionCookie/clearSessionCookie`, `authorizeSession/csrfAllowed`, `checkpointSessions/restoreSessions`. Capacity 1–4096, independent 256-bit session and CSRF tokens, monotonic TTL at most 24 hours. Callers validate credentials and authorize principals; malformed/duplicate target cookies are anonymous, strict public cookie parsing is unchanged. Session cookies are HttpOnly and SameSite=Strict; use Secure outside local development and verified TLS for secrets. Mutating requests require matching Origin and X-CSRF-Token when using the CSRF guard; authority checking alone is not CSRF protection. Checkpoints use private atomic file replacement in a trusted directory, single owner, no encryption; join request tasks before destroying the store.

`lib/web_mvt` compiles trusted templates through `templates/add/addFile/validate/render/addView` with typed `Page{status, template, layout, model}` and escaped inserted JSON values. Template syntax supports substitutions, conditions, loops, partials, layout and named sections; no arbitrary code execution or raw untrusted templates. Compiled instructions use numeric dispatch; rendering uses shared immutable JSON source spans, lazy field scopes, cached decoded strings and array views, and direct checked buffer appends for number/boolean lexemes. HTML escaping and the original limits remain enforced. Limits: 128 templates, 128 KiB source, 4096 instructions per template, nesting 24, 32768 render steps, 1 MiB per output buffer and 2 MiB total render budget.

`lib/ws` exposes `upgrade/read/send/sendClose`: validate origin, require masked client frames, max 128 KiB messages and 1024 fragments/frames per read. `lib/sse` exposes `start/event/finish`. Explicitly authorize stream upgrades and maintain deadlines, connection ownership and checked framing. See shipped demo/test fixtures for signatures and allowed request shapes.

## BitTorrent

The native v1 engine uses raw bytes/bytearrays for metadata, piece hashes, verified data and buffers; hexadecimal remains at specific legacy wire/HTTP and resume boundaries. The supported subset includes v1/hybrid-v1 layout and magnet parsing, HTTP(S)/UDP trackers, compact IPv4/IPv6 peer discovery and bounded DHT, peer-wire framing, adaptive rarest-first/endgame scheduling, request expiry, bandwidth metrics, verified-piece disk writes, resume and bounded peer serving. Pure-v2 Merkle/file-tree verification and complete BEP coverage remain open; no Tor integration.

| Module | Main entry points / responsibilities |
|---|---|
| bencode / torrent | Binary-safe metadata validation; torrentParse, torrentFromBytes, torrentRead, TorrentError |
| bittorrent | magnetParse returns MagnetInfo; tracker announce, peer handshakes, compact endpoint/bitfield helpers |
| bt_download | btDownloadCreate, btDownloadAcceptBlockBytes, btDownloadProgress, verified-piece and resume state |
| bt_client | btClientDownloadWithSeedOptions returns Result[DownloadReport, DownloadFailure]; transfer/cancellation/seed/web-seed policy |
| bt_discovery, bt_dht_routing, bt_tracker_async, bt_async | Bounded discovery, DHT identity/cache/routing, tracker/peer polling |

Use typed results and cleanup; do not reintroduce removed metadata maps or hex block acceptance wrappers. Preserve validated torrent paths and piece hash verification before publication or serving; logical sizing is not guaranteed physical allocation. Cache/resume files are versioned/checksummed; only the current alternating-generation resume format is supported. Network operations have bounded timeouts/peer counts, explicit stream ownership, no deterministic guarantees for arbitrary public swarms. Local mock peers/tracker tests qualify behavior, not full public-network parity. Known dual-stack DHT fixture issue remains listed in [testing](TESTING.md).

## Native desktop

AppKit on macOS, X11 on Linux by default; optional wxWidgets GTK3 bridge for Wayland, selected via `TJ_GUI_BACKEND=wayland` or `auto`. Linux needs development headers and a working display; macOS needs Command Line Tools and a graphical session. wxMSW bridge compile checks exist, but Windows compiler/runtime/packaging is not qualified. Ordinary native programs need no GUI library.

```sh
./tjc-stage2-rebuilt build examples/tj-native-gui.tj -O3 -o tj-native-gui
./tj-native-gui
sh dist/scripts/package-gui-app.sh ./tj-native-gui TJNative.app
```

On Linux the packager accepts a directory destination; on macOS it creates and locally signs an app bundle. `--companion` includes a sibling executable; the packaged executable is `app` on Linux. See the packager for platform-specific signing requirements.

```tj
import "native/concurrency"
import "lib/gui"

fn main():
    if !gui::open("Hello", 320, 180):
        throw "GUI unavailable"
    try:
        let layout = gui::column(12, 12, 280, 8)
        let button = gui::button(layout, "Close")
        var running = true
        while running:
            let event = gui::poll()
            match event.kind:
                Idle:
                    taskYield()
                Click:
                    if event.widget == button.id:
                        running = false
                Closed:
                    running = false
                Failed:
                    throw "GUI event failure"
    finally:
        gui::close()
```

| API group | Entry points / notes |
|---|---|
| Window/layout | open, openWindow, useWindow, activeWindow, windowSize, closeWindow, close, column, gridCell, place, anchorWidth, anchorHeight; 16 windows, 128 process-wide controls. |
| Events/callbacks | poll, pollNow, dispatcher, onClick, offClick, dispatch; queued IDs rather than managed pointers; poll up to 64 OS events. |
| Controls | button, checkbox/checked/setChecked, progress/getProgress/setProgress, get/set, enable/show/focus/remove, logView, textArea (4096 UTF-8 bytes); lists up to 64 values; tables up to eight columns and 64 rows; tabs and selection use zero-based indices. |
| Canvas | canvas, rectangle, line, drawText, imageRGB, imageFile, clear, measureTextSize, scale; RGB values are integer colors, drawText baseline coordinates, retained commands (512 process-wide), RGB tiles up to 682 pixels, bounded file data (8 MiB encoded, 1024 pixels per axis, 16 live images). Use trusted image paths. |
| Native features | shortcut, menuItem, accessibilityLabel, clipboard/setClipboard, openFile/openFiles/chooseDirectory/saveFile. AppKit menu/accessibility features are backend-dependent; X11 bounded selection requires pumping events. Dialogs return empty on cancellation; openFiles max 64. |
| Worker handoff | mailbox, tryPost, tryReceive, closeMailbox, destroyMailbox; bounded 1–256 messages, 4096 bytes each, tryReceive returns Option[string], full/closed posting returns false. Join users before destruction. |

`lib/gui_geometry` provides transforms, clipped paths, strokes, cubic curves, rowWidths and responsiveRow/refresh. All GUI calls except the intended synchronized mailbox APIs belong on the main task. Initialize the interface before spawning workers. Do not manufacture IDs or share mutable controls. Provider/dialog failure is an exception, not a fake selection; modal waits may park the main mutator. Desktop archive manager and Torrent GUI use these APIs; see examples/tj-archive-gui.tj and the released desktop fixture scripts. Headless file-operation tests do not establish interactive desktop qualification.

## Further source and qualification

Use the current modules and [test procedures](TESTING.md) for supported signatures and limits. Historical release narratives live in [CHANGELOG.md](../CHANGELOG.md); do not apply earlier guide limitations to features subsequently implemented, or treat old test logs as current release evidence.
