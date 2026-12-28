# Phase I hardening preview

The loopback-only development framework is not a production-certified server. No Go or Python application runtime is required. Eight native builtins have been added (199 total); TLS and gzip require optional trusted system providers. All application protocol and data logic remains TJ.

## Data and networking

- `tcp::resolve(host,timeoutMs)` uses the bounded existing native network worker pool (16 slots, at most 32 numeric addresses). Cancellation abandons the result; OS DNS may still finish in a worker. `tcp::connectHost` shares an overall deadline across candidates. No IDN conversion or scoped IPv6 addresses.
- `tls::clientContext(verifyName,caFile,certFile,keyFile)` and `tls::serverContext(certFile,keyFile,clientCA)` create reusable contexts. Empty client certificate and key mean no client credentials; nonempty server client CA requires verified client certificates. `tls::connectContext`, `wrapContext`, `resumed`, `closeContext` are explicit ownership APIs. Freeze configuration before sharing. Context close prevents new streams, established streams retain provider references. Maximum 64 contexts, 256 streams. Short provider operations share a mutex, not waits. TLS 1.2 resumption is tested; TLS 1.3 tickets/renewal depend on provider behavior. mTLS validates trust but does not automatically map a certificate to an application principal. No ALPN, HTTP/2, certificate hot reload or public listener added.
- Chunk extensions are strictly parsed; trailers are declared, bounded, kept separate and limited to integrity fields. They are not automatically verified digests. No arbitrary request trailers, trailer generation API, or HTTP/2.
- `json::incremental`, `feed`, `finish` parse a bounded single document across arbitrary byte splits; final scalar and Unicode validation uses `parse`. Retains full source (1 MiB) and does not emit streaming SAX events. Discard after failure. NDJSON remains available.
- Generate typed serializers from dedicated public struct-only schema modules, with primitive, nested record, array, string-map and Option fields. Example:
  ```sh
  python3 scripts/build/derive-json.py --schema examples/json_model.tj --module examples/json_model --output examples/json_model_json.tj --namespace jsonderived --type Person
  ```
  See the checked-in generated example for the actual namespace/type selection. The generator is development-only; compile generated TJ alongside the schema. No general reflection, deserializer derivation, class/private member exposure or arbitrary generic type derivation. Depth/collection limits apply.

## Application security

- `webfeatures::multipart` accepts a bounded body (1 MiB, 64 parts), strict ASCII boundary, quoted disposition parameters, binary body, optional media type. Client filenames are only metadata. `saveUpload(part,trustedPath)` writes an owner-only regular file at a separately chosen application path; do not use client names or request-derived paths, and use an application-owned trusted directory. No streaming multipart disk spill, nested multipart or RFC 5987 filename support.
- `checkpointSessions` and `restoreSessions` explicitly save/restore live session records. Stored tokens are sensitive credentials. Native file primitives reject symlinks, nonregular files, wrong ownership, multiple hardlinks and group/other access; replacement uses a 0600 temporary file, fsync and rename in the same trusted parent. No encryption at rest, directory fsync guarantee, multi-process locking, transactional database or automatic revocation durability. Checkpoint after state changes; protect/delete backups. Clock changes may affect expiry. Never expose storage via static routes.
- `web::Decision` and `web::useAuthorizer` implement typed allow/unauthenticated/forbidden decisions; `webfeatures::authorizeSession` checks a live session, CSRF for unsafe methods and an application-supplied principal/route policy. Configure actual credential verification in the application before session creation; never accept identity supplied by the client. Stream routes also pass authorization before upgrades. No bundled password hashing/identity provider or role database.
- `compressPublic` is opt-in gzip for public compressible responses only. No ambient credentials, principal, range, private/no-store/no-transform response, cookie-setting or existing encoding. Do not install on secret-bearing responses or where reflected attacker data is combined with secrets. Not automatic global compression. System zlib loaded on demand; no application compression dependency otherwise.
- WebSocket errors distinguish protocol errors, invalid UTF-8 and oversize; version mismatch receives 426. Close frames are best effort on a broken TCP stream. Bounded fragmentation/control tests are not complete RFC 6455 or Autobahn certification.
- The callable-array lock fix applies to both compilers; `phase_i_callable_parallel_test` is the original two-task reproducer. HTTP reader scratch reuse and exact route lookup reduce repeated temporary allocation and route splitting; no promise of lower process RSS without controlled measurements.
- `webtest::dispatch` and `expect` test typed routes in process. The Python harness performs real loopback framing, seeded invalid requests, protocol errors, DNS, TLS and mTLS; not an exhaustive independent security audit or coverage-guided fuzzer. Treat remaining public exposure and security review as release gates.

## Tests

`sh scripts/test/test-web-library.sh ./tjc ./tjc-stage2-rebuilt` includes original and extended tests plus `native_web_hardening.py`. `TJ_WEB_SKIP_TLS=1` explicitly omits native TLS checks. Use `--waves` in `tests/native_web_load.py` for multiple successive client batches on a single server. Each request body/status is verified; sampled RSS is not maximum RSS, and short loopback runs are not internet performance.

`sh scripts/test/test-math-library.sh` includes the rational-oracle edge suite for exact finite mean/sumprod. Comprehensive platform and long-run qualification, all remaining Phase 6 optimization, and broader protocol/security certification remain separate work.
