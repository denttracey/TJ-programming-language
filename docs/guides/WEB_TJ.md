# Phase I: concurrent native TJ web development server

Public protocol, routing and web feature code is written in TJ. The C runtime supplies POSIX socket calls, readiness polling, secure random bytes and a dynamically loaded OpenSSL 3 provider for raw TLS streams. The existing libcurl-based HTTP/HTTPS GET client remains available. No Go or Python application runtime is required. The local development server binds only IPv4 loopback (127.0.0.1); this is **not a production public-facing server**.

## Local demo

```sh
./tjc-stage2-rebuilt build examples/tj-web-demo.tj -O3 -o tj-web-demo
./tj-web-demo 8080
```

Open `http://127.0.0.1:8080/app` in a browser. `/` returns plain text; `/health` returns JSON; POST `/echo` validates JSON; `/user/:name` returns a decoded path parameter; `/app`, `/form` and `/style.css` demonstrate HTML, escaped forms and static assets; `/events` emits a finite SSE stream; `/socket` demonstrates a bounded WebSocket echo for non-browser clients (no Origin header accepted).

```sh
curl http://127.0.0.1:8080/
curl http://127.0.0.1:8080/health
curl -X POST -H 'Content-Type: application/json' -d '{"message":"TJ"}' http://127.0.0.1:8080/echo
curl http://127.0.0.1:8080/user/Hello%20TJ
curl -N http://127.0.0.1:8080/events
```

Arguments: `port [connection-count [requests-per-connection [concurrency [request-timeout-ms [cert.pem key.pem [client-ca.pem]]]]]]`. A connection count of 0 (default) runs indefinitely, even when idle. Positive count stops admission after that many accepted connections (including malformed clients) and drains active tasks. For compatibility, a positive count defaults to one request per connection; otherwise 100. Concurrency defaults to 16 (1–128), request timeout defaults to 5,000 ms (1–120,000), requests per connection is 1–100. Use Ctrl-C for the command-line demo. Application-managed shutdown uses `web::serveUntil` and an atomic stop flag.

## Libraries and contracts

### TCP and TLS (`lib/tcp.tj`, `lib/tls.tj`)

- `tcp::connect(host,port,timeoutMs)` connects to a numeric IPv4/IPv6 endpoint. `tcp::listenLocal(port)` creates an IPv4 loopback listener (0 selects a free port). `tcp::accept(listener,deadline)` uses an absolute monotonic deadline; `tcp::acceptMaybe(listener,timeoutMs)` returns a stream with fd=-1 on timeout. `tcp::Timeout.Expired(operation)` is a typed error for readiness/read/write/handshake expiry. `tcp::sendAll`, `tcp::readInto`, `tcp::receiveExact`, `tcp::close` and `tcp::closeListener` implement partial binary I/O and explicit cleanup. Read cap 1 MiB per operation. Handles are single-owner mutable records; do not copy raw fd/handle integers, use after close, or share stream ownership concurrently. Listener ownership remains with the caller of web serve. No automatic finalizers.
- `tls::available()` checks for a trusted OpenSSL 3 shared library. `tls::connect(numericHost,port,verifyName,caFile,timeoutMs)` connects and verifies the certificate chain and DNS or IP identity. Empty CA path selects provider defaults; no insecure verification switch or plaintext fallback. `tls::wrapServer(stream,certFile,keyFile,timeoutMs)` upgrades an accepted TCP stream and closes it on failure. `tcp` read/write functions work for both plain and TLS streams. TLS minimum version 1.2. Provider contexts and sessions use a bounded native handle table (256). Short OpenSSL operations are serialized by a native mutex; actual waits are nonblocking readiness polling. Explicit close attempts close-notify once, then releases provider state and fd; full bidirectional close-notify exchange is not guaranteed. Reusable `tls::clientContext` and `tls::serverContext` cache provider configuration; `tls::connectContext` resolves hostnames, `wrapContext` upgrades an accepted stream, `resumed` reports provider session reuse and `closeContext` releases ownership. `tcp::resolve` and `connectHost` use the bounded native DNS worker pool (ASCII names; no scoped IPv6 or IDN conversion). Client session caching is context-scoped, TLS 1.2 resumption is tested; TLS 1.3 ticket timing is provider-dependent. A nonempty server client CA requires verified client certificates. No ALPN. Unencrypted PEM private keys only; no interactive password prompting. TLS provider optional for non-TLS apps. The frozen VM rejects native-only builtins.

### TLS demo

Provide an installed, supported OpenSSL 3 shared library. Linux resolves `libssl.so.3`; macOS tries common Homebrew paths (`/opt/homebrew/opt/openssl@3/lib/libssl.3.dylib` or `/usr/local/opt/openssl@3/lib/libssl.3.dylib`) and the loader search path. Override with `TJ_TLS_LIBRARY` pointing to a trusted absolute library file. Never choose an untrusted shared library. OpenSSL is not bundled, not installed automatically, and not required for ordinary applications.

For local testing only, generate a short-lived self-signed test certificate/key with the OpenSSL command-line tool (the test harness also does this in a temp directory):

```sh
openssl req -x509 -newkey rsa:2048 -nodes -days 1 -keyout key.pem -out cert.pem \
  -subj '/CN=127.0.0.1' -addext 'subjectAltName=IP:127.0.0.1,DNS:localhost'
./tj-web-demo 8443 0 100 16 5000 cert.pem key.pem
# separate terminal; verify rather than bypassing certificate checks
curl --cacert cert.pem https://127.0.0.1:8443/health
```

Keep private keys private. The demo only binds loopback. Test certs are not production certificates.

### HTTP (`lib/http.tj`)

`parse`, `parseHead`, `reader`, `readNext`, `readRequest`, `header`, `response`, `text`, `setHeader`, `encode`, `encodeConnection`, `get`. Strict origin-form HTTP/1.0 and 1.1, Host required for 1.1. Headers ≤16 KiB, ≤64 fields, body ≤1 MiB, response headers ≤32 and ≤16 KiB. Reject duplicated request fields, folded lines, bad control bytes, invalid lengths, Expect, ambiguous Content-Length + Transfer-Encoding, unsupported transfer coding, malformed chunks and excess chunks (4096). Bounded chunk extensions are syntax-checked; trailers must be declared and use the integrity-field allowlist (Digest, Content-Digest, Repr-Digest, X-Checksum-*), are exposed separately by `http::trailer`, and cannot override request headers. `readNext` retains pipeline bytes and uses one absolute deadline across headers and body; `readRequest` is single-request compatibility API rejecting buffered trailing bytes. `keepAlive` honors Connection and version. HEAD suppresses body. Responses permit validated additional fields, not framing-header overrides; 204 cannot have a body or Content-Length. Chunked response API: `chunkedHead`, `writeChunk`, `finishChunks`. Streaming routes must own framing and return/close. `get(url)` remains the existing verified libcurl GET with 4 MiB body limit and fixed transport timeouts; arbitrary methods/headers, redirects, pooled client, HTTP/2/3 not added. Use application-approved URLs.

### Router and concurrent server (`lib/web.tj`)

`router`, `add`, `dispatch`, `jsonResponse`, `useGuard` (Request -> bool), `useFilter` (Request, Response -> Response), `addStream` (Stream, Reader, Request -> void). Route syntax `/user/:name`; exact/literal segments take precedence over parameter segments, then explicit method wins over HEAD fallback to GET. Equal-specificity matches use registration order. Decoded path parameters live in `request.params`; `web::query` returns ordered decoded key/value pairs, preserving duplicates and mapping `+` to space. Invalid escapes, UTF-8, encoded slashes/backslashes, dot segments and control bytes are rejected. Ordinary routes reject upgrade requests; GET-only exact streaming routes are explicit. Guards run before handlers; regular filters run after dispatch; streaming handlers must emit their own validated security headers and protocol checks. Freeze the router/middleware configuration before serving; state captured by handlers must be synchronized by the application.

```tj
import "lib/web"
import "lib/http"
import "lib/tcp"
fn user(request: http::Request) -> http::Response:
    return http::text(200,request.params["name"])
fn main():
    let router = web::router()
    web::add(router,"GET","/user/:name",fnref[http::Request,http::Response](user))
    let listener = tcp::listenLocal(8080)
    try:
        web::serve(listener,router,0,16,5000,100)
    finally:
        tcp::closeListener(listener)
```

`serve` manages one lightweight task per accepted connection, bounded by concurrency. When full, stop accepting until a completion is reaped: OS backlog supplies backpressure, not an unbounded task queue. Idle accept polls every 250 ms; client timeout never terminates listener. Each connection has its own reader, per-request and write deadlines, max request count and explicit cleanup. Errors from one handler/peer are connection-local; 400 malformed, 408 request expiry, 500 handler errors. Idle keep-alive closes. `serveTLS(...,cert,key)` uses the same task loop with verified TLS provider, no automatic plaintext fallback. `serveUntil(listener,router,stopHandle,concurrency,timeoutMs,maxRequests)` stops admitting on nonzero atomic flag and drains; a full server may wait for a connection to complete before observing the flag. Cancelled server tasks cancel/reap children and drain/destroy completion channel; application handler code must cooperate with cancellation. No general CPU time limit for arbitrary application handler functions, no external exposure, no OS signal handler beyond process interruption. Request tasks must not close listener or destroy shared state; close it after server returns.

### JSON (`lib/json.tj`)

Validated documents preserve exact source lexemes, strict UTF-8/number/escape parsing, depth ≤64 and source ≤1 MiB. `kind`, `stringValue`, `numberText`, `boolValue`, `items`, `members`, `quote`, `array`, `object`; materialized objects reject duplicate decoded keys and cap at 4096. Explicit serializers: `fromString`, `fromInt`, `fromFloat` (reject nonfinite), `fromBool`, `nullValue`, `array`, `object`. Automatic source-derived serializers are available for explicit public data schemas via `scripts/build/derive-json.py`; no unrestricted runtime reflection. `incremental`, `feed`, `finish` accept an arbitrary single document incrementally, retain bounded source, and finalize scalar, Unicode and grammar validation at finish. Additional streaming is newline-delimited JSON (`lineReader`, `feedLines`, `finishLines`, `encodeLine`), bounded record and fragment size 1 MiB, ≤4096 records per feed. Consume returned batches promptly; discard reader after parse failure.

### Web features (`lib/web_features.tj`, namespace `webfeatures`)

- `addStatic(router,path,type,bytes)` registers immutable preloaded asset at an exact allowlisted route. `addStaticFile` reads a **developer-controlled, pre-size-checked** file at setup, then registers the bytes; never pass any request-derived filename. Asset body ≤1 MiB. File read itself uses existing readBytes and is not bounded before allocation; do not pass arbitrary files. No recursive directory serving or untrusted symlink path resolution. This design never opens a file based on an incoming URL.
- `escapeHtml`, `render(template,map[string]string)`, `html`: trusted template source, {{key}} placeholders escaped for HTML text/quoted attributes; not JS/CSS/URL contexts. Input/output bounded; no raw injection. `form` accepts URL-encoded bodies ≤16 KiB; `multipart` accepts bounded multipart/form-data with binary part data, and `saveUpload` writes only to an application-chosen trusted path (never the supplied filename).
- `cookies`, `setCookie`, `setSessionCookie`, `clearSessionCookie`: validate cookie names/values, reject duplicates, HttpOnly/SameSite=Strict/Path=/, Secure when true (false only explicit loopback testing). `sessions`, `createSession`, `findSession`, `sessionFromRequest`, `revoke`, `closeSessions`: in-memory synchronized bounded table (1–4096), 256-bit random opaque session and CSRF identifiers, monotonic expiry (≤24h), revocation. Application authenticates the principal before creation; no built-in password database or automatic credential validation. `checkpointSessions` and `restoreSessions` persist bounded records using owner-only atomic replacement; `authorizeSession` checks a stored principal, CSRF and an application policy; `web::useAuthorizer` integrates policies before dispatch. Caller must stop tasks before destroying session store. Never log tokens. Sessions are process-local unless explicitly checkpointed and restored; no multi-process transaction or automatic durable checkpoint.
- `csrfAllowed` verifies validated live session, exact expected Origin and X-CSRF-Token for unsafe methods. Safe methods must remain side-effect-free. `sameOrigin`, `cors`, `preflight`: exact explicit origin and method/header allowlists, no wildcard credentials. `securityHeaders` filter adds nosniff, frame denial, no-referrer and restrictive CSP. Applications must configure/enable security guards, authentication/authorization and TLS. These helpers do not constitute production security assurance.

### Streaming (`lib/ws.tj`, `lib/sse.tj`)

`ws::upgrade` validates HTTP/1.1 GET, canonical 16-byte Base64 key, version 13, Connection/Upgrade, body empty, explicit origin (empty accepts only absence); then emits RFC 6455 accept handshake. `ws::read` reads masked frames and assembles fragmented messages (≤128 KiB, ≤1024 fragments, one deadline); validates UTF-8 text, control lengths/close codes, handles interleaved ping/pong; `ws::send` sends unmasked final server frames. Application handles ping/pong and close for ordinary frames and closes stream on failure. No extensions, compression, client WebSocket API, unbounded message queues or full RFC conformance claim. Protocol failure may reset TCP before close frame arrives. SSE `start`, `event`, `finish` use HTTP/1.1 chunked framing, bounded event data with validated fields; finite or application-driven streams occupy one connection slot until return, no automatic reconnect state/event replay. All routes remain local.

See [the hardening guide](WEB_HARDENING.md) for derivation commands, authorization, persistence, compression, and qualification boundaries.

## Qualification

```sh
sh scripts/test/test-web-library.sh ./tjc ./tjc-stage2-rebuilt
python3 tests/native_web_load.py --clients 16 --requests 25 --slots 16 --repetitions 3 ./tjc ./tjc-stage2-rebuilt
TJ_SANITIZER_FIXTURES="phase_i_web_features_test phase_i_server_lifecycle_test phase_i_http_test phase_i_json_test" sh scripts/test/test-native-sanitizers.sh all
```

Web suite includes earlier profile/GC matrix, binary TCP echo, verified libcurl HTTPS; new feature profile/GC matrix, server stop/cancellation, idle timeout, stalled peer fairness, admission cap, persistent/pipelined framing, malformed chunk rejection, static and escaped form response, SSE, WebSocket masking/fragment/control frames, and raw TLS in both client/server directions with trust/identity failures and plaintext rejection. Python and OpenSSL CLI are development-only. If OpenSSL 3 provider cannot be installed, `TJ_WEB_SKIP_TLS=1 sh scripts/test/test-web-library.sh ...` explicitly skips new TLS stream integration, not a full qualification. `TJ_TLS_LIBRARY` is honored by the new TLS test harness. No external network needed.

Benchmark builds the same demo with each compiler and performs identical verified keep-alive requests under pthread/fiber configurations; outputs throughput, p50/p95, sampled peak RSS (Linux procfs/macOS ps, not true maximum RSS). Report hardware, GC settings, concurrent workloads and repetitions; do not compare one noisy run as definitive. The earlier callable-array for-each stall was traced to nested writer/reader locking in sequenceLen and corrected in both compilers; the dedicated parallel fixture guards the fix. Source and golden propagation diagnostic normalization resolves real paths before replacing temporary directory strings; no language semantics changed.

For ASan/UBSan on the actual loopback server, rather than only no-argument fixtures, use `python3 tests/native_web_sanitizers.py ./tjc ./tjc-stage2-rebuilt` (add `--skip-tls` only when the provider is unavailable).

## Reusable model-view-template pages

`lib/web_mvt.tj` adds a first-party MVT layer over the existing router. See `examples/web_mvt_test.tj` and `examples/web_assets/mvt/` for runnable registration, view and layout code.

- **Model:** application-owned `json::Document`; data may come from a repository, database or file. No ORM is implied.
- **View:** a typed request handler returning `webmvt::Page{status, template, layout, model}`. Register with `webmvt::addView`.
- **Template:** register trusted HTML files once at startup with `addFile`, or trusted strings with `add`. Call `webmvt::validate(engine)` after registration to catch missing partials and include cycles before serving traffic.

| Task | Template syntax |
| --- | --- |
| Render model values | `{{title}}`, `{{customer.name}}`, `{{root.title}}`, and `{{.}}` for the current item |
| Branch | `{{#if enabled}}…{{else}}…{{/if}}` and `{{#unless enabled}}…{{/unless}}` |
| Repeat | `{{#each items}}…{{else}}No items{{/each}}` with `@index`, `@first` and `@last` |
| Include a partial | `{{> navigation}}` or `{{> product-card @with product}}` |
| Insert the page in a layout | `{{@body}}` |
| Pass content to a layout slot | `{{#section heading}}…{{/section}}` in the page and `{{@section heading}}` in its layout |
| Add a template comment | `{{! comment}}` |

Loop indexes start at zero and the inner loop supplies metadata inside nested loops.
`@first` and `@last` also work in conditions. An unfilled layout section is empty.
Each page section belongs at the top level and may be defined once. Registration
compiles templates and rejects malformed blocks. Complete registration before
serving requests so concurrent handlers can share the registry. Compiled templates
are limited to 4,096 instructions per file, 24 levels of nesting, 32,768 render
steps, and 1 MiB per output buffer with a 2 MiB budget across the render.

Use interpolation in HTML text and quoted ordinary attributes. Handle URL policy
in application code and keep interpolated values out of executable JavaScript and
CSS. Source HTML and template paths should come from the application. The native
escaping path writes model strings directly into the response buffer. HTTP 405
responses advertise the matching methods through the `Allow` header, including
`HEAD` when the route supports `GET`.

```sh
python3 tests/native_web_mvt.py ./tjc ./tjc-stage2-rebuilt
sh scripts/test/test-web-library.sh ./tjc ./tjc-stage2-rebuilt
```
